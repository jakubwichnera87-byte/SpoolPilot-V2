"""Experimental, user-initiated read access to Bambu Cloud."""
from http.client import HTTPSConnection, HTTPException
from http.cookies import SimpleCookie, CookieError
import json
import re
import secrets
import ssl
from threading import Lock, Timer
import time

HOSTS={"global":"api.bambulab.com","cn":"api.bambulab.cn"}
LOGIN="/v1/user-service/user/login"
EMAIL="/v1/user-service/user/sendemail/code"
WEB={"global":"bambulab.com","cn":"bambulab.cn"}
CSRF="/api/csrf"
TFA="/api/sign-in/tfa"
PREFERENCE="/v1/design-user-service/my/preference"
BROKERS={"global":"us.mqtt.bambulab.com","cn":"cn.mqtt.bambulab.com"}
DEVICES="/v1/user-service/my/bind"
TASKS="/v1/user-service/my/tasks"
LIMIT=2*1024*1024
PAGE=20


class CloudError(Exception):
    pass


def cookie(response,key):
    for name,value in response.getheaders():
        if name.casefold()=="set-cookie":
            fields=SimpleCookie(value)
            if key in fields:
                return fields[key].value


def exchange(region,path,payload=None,token=None):
    """Fixed origin, no redirects, no raw error messages or cookie jar."""
    web=path in (CSRF,TFA)
    host=(WEB if web else HOSTS)[region]
    headers={"Accept":"application/json","User-Agent":"SpoolPilot-V2/0.1"}
    if path==TFA:
        csrf=exchange(region,CSRF)
        headers.update({"Cookie":"bbl_csrf_token="+csrf,"x-bbl-csrf-token":csrf,
                        "Origin":"https://"+host,"Referer":"https://"+host+"/"})
    if token and not web:
        headers["Authorization"]="Bearer "+token
    conn=HTTPSConnection(host,timeout=12,context=ssl.create_default_context())
    body=None
    if payload is not None:
        headers["Content-Type"]="application/json"
        body=json.dumps(payload).encode()
    try:
        conn.request("GET" if body is None else "POST",path,body,headers)
        response=conn.getresponse()
        if response.status==429:
            raise CloudError("Limit żądań Bambu Cloud. Spróbuj później.")
        if response.status in (401,403):
            raise CloudError("Odmowa dostępu. Sprawdź region i zaloguj się ponownie.")
        if response.status!=200:
            raise CloudError("Bambu Cloud nie przyjęło żądania.")
        raw=response.read(LIMIT+1)
        if len(raw)>LIMIT:
            raise CloudError("Odpowiedź Bambu Cloud jest za duża.")
        if path==CSRF:
            value=cookie(response,"bbl_csrf_token")
            if not value or len(value)>2048 or not re.fullmatch(r"[A-Za-z0-9._%+/=~-]+",value):
                raise CloudError("Bambu nie potwierdziło sesji weryfikacji. Spróbuj ponownie.")
            return value
        result=json.loads(raw or b"{}")
        if not isinstance(result,dict):
            raise CloudError("Nieznany format odpowiedzi Bambu Cloud.")
        if path==TFA and not result.get("accessToken"):
            result["accessToken"]=cookie(response,"token")
        return result
    finally:
        conn.close()


def string(value,limit=256):
    if not isinstance(value,str) or not 1<=len(value)<=limit or any(ord(c)<32 for c in value):
        raise CloudError("Sprawdź dane logowania lub format odpowiedzi Cloud.")
    return value


def project(row,keys):
    return {k:row[k] for k in keys if k in row and type(row[k]) in (int,float,str)}


def task_list(rows,serial):
    tasks=[]
    for row in rows:
        if not isinstance(row,dict) or row.get("deviceId")!=serial or type(row.get("status")) is not int or row["status"] not in (1,2,4):
            continue
        task=project(row,("title","deviceId","status","startTime","endTime","weight","costTime"))
        if type(row.get("id")) not in (str,int):
            continue
        task["id"]=str(row["id"])
        parts=row.get("amsDetailMapping")
        if parts is not None:
            if not isinstance(parts,list) or len(parts)>100 or not all(isinstance(p,dict) for p in parts):
                continue
            task["amsDetailMapping"]=[project(p,("ams","amsId","slotId","weight","filamentType","targetFilamentType")) for p in parts]
        if len(json.dumps(task))<=10000:
            tasks.append(task)
    return tasks


def active_plan(region,serial,token,ids):
    """Fetch strictly matched running tasks. Never select by title or list order."""
    from cloud import materials
    try:
        payload=exchange(region,f"{TASKS}?limit={PAGE}&offset=0",token=token)
        rows=payload.get("hits")
        if not isinstance(rows,list):
            return dict(reason="missing")
        matches=[row for row in task_list(rows[:PAGE],serial) if row["id"] in ids]
        if len(matches)!=1 or matches[0]["status"] not in (1,4):
            return dict(reason="ambiguous" if len(matches)>1 else "missing")
        row=matches[0]
        if not row.get("weight"):
            return dict(reason="weight")
        try:
            parts=materials(row)
        except (ValueError,TypeError):
            return dict(reason="conflict")
        plan=dict(grams=sum(p["amount"] for p in parts)/100)
        if len(parts)==1 and parts[0]["slot"] and parts[0]["material"]:
            plan.update(slot=parts[0]["slot"],material=parts[0]["material"])
        elif len(parts)>1 and all(part["slot"] for part in parts):
            # This remains a plate plan, even when several tool rows use one tray.
            # No reel identity is implied by these amounts.
            amounts={}
            for part in parts:
                slot=part["slot"]
                amounts[slot]=amounts.get(slot,0)+part["amount"]
            plan["slotGrams"]={slot:amount/100 for slot,amount in sorted(amounts.items())}
        return plan
    except (OSError,ValueError,TypeError,HTTPException,CookieError,RecursionError,OverflowError,CloudError):
        return dict(reason="unavailable")


class Account:
    """One opaque handle per login, never expose the upstream bearer to WebView."""
    def __init__(self):
        self.lock=Lock()
        self.entries={}
        self.pages={}

    def forget(self,key):
        with self.lock:
            self.entries.pop(key,None)
            self.pages.pop(key,None)

    def confirmed(self,task):
        """Only the account's current REST page can close a missed live result."""
        receipt=task.get("receipt")
        if not isinstance(receipt,str):
            return False
        with self.lock:
            for key,page in self.pages.items():
                entry=self.entries.get(key)
                if entry and entry[0]>time.monotonic() and page.get(receipt)==task:
                    return True
        return False

    def store(self,region,kind,value):
        ttl=300 if kind!="ready" else 900
        key=secrets.token_urlsafe(32)
        with self.lock:
            if len(self.entries)>=8:
                raise CloudError("Zamknij poprzednią sesję lub poczekaj na jej wygaśnięcie.")
            self.entries[key]=(time.monotonic()+ttl,region,kind,value)
        timer=Timer(ttl,self.forget,args=(key,))
        timer.daemon=True
        timer.start()
        return dict(session=key,step=kind)

    def send_code(self,region,email):
        if not re.fullmatch(r"[^@\s]+@[^@\s]+",email):
            raise CloudError("Podaj adres e-mail konta Bambu.")
        sent=exchange(region,EMAIL,{"email":email,"type":"codeLogin"})
        if sent.get("error") or sent.get("success") is False or sent.get("code") not in (None,0,"0"):
            raise CloudError("Bambu nie potwierdziło wysłania kodu.")
        return self.store(region,"email",email)

    def authorize(self,region,result,account=None):
        token=result.get("accessToken")
        if token:
            if not re.fullmatch(r"[!-~]+",string(token,8192)):
                raise CloudError("Nieprawidłowa sesja Cloud.")
            return self.store(region,"ready",token)
        if result.get("tfaKey"):
            return self.store(region,"tfa",string(result["tfaKey"],2048))
        if account and result.get("loginType")=="verifyCode":
            return self.send_code(region,account)
        raise CloudError("Logowanie nie powiodło się lub wymagany jest inny sposób weryfikacji.")

    def broker(self,key,serial):
        """Resolve a bound device and MQTT username server-side. No tokens in UI responses."""
        import base64
        with self.lock:
            entry=self.entries.get(string(key))
        if not entry or entry[0]<=time.monotonic() or entry[2]!="ready":
            raise CloudError("Zaloguj się ponownie do Bambu Cloud.")
        _,region,_,token=entry
        if not isinstance(serial,str) or not re.fullmatch(r"[a-zA-Z0-9]{5,40}",serial):
            raise CloudError("Sprawdź numer seryjny.")
        devices=exchange(region,DEVICES,token=token).get("devices")
        if not isinstance(devices,list) or not any(isinstance(x,dict) and x.get("dev_id")==serial for x in devices):
            raise CloudError("Drukarka nie jest przypisana do tego konta.")
        user=None
        try:
            # JWT is a username hint only. The broker validates the bearer.
            encoded=token.split(".")[1]
            user=json.loads(base64.urlsafe_b64decode(encoded+"="*(-len(encoded)%4))).get("username")
        except (IndexError,ValueError,TypeError,AttributeError,RecursionError):
            pass
        if not isinstance(user,str) or not re.fullmatch("u_[0-9]{1,30}",user):
            uid=exchange(region,PREFERENCE,token=token).get("uid")
            if not re.fullmatch("[0-9]{1,30}",str(uid)):
                raise CloudError("Brak identyfikatora konta dla MQTT.")
            user="u_"+str(uid)
        with self.lock:
            if self.entries.get(key)!=entry or entry[0]<=time.monotonic():
                raise CloudError("Sesja wygasła.")
        return BROKERS[region],user,token

    def call(self,data):
        action=data.get("action")
        if action in ("login","email"):
            region=string(data.get("region"))
            if region not in HOSTS:
                raise CloudError("Sprawdź region.")
            account=string(data.get("account")).strip()
            if not account:
                raise CloudError("Podaj konto.")
            if action=="email":
                return self.send_code(region,account)
            result=exchange(region,LOGIN,dict(account=account,password=string(data.get("password"),1024)))
            return self.authorize(region,result,account)
        key=string(data.get("session"))
        if action=="logout":
            self.forget(key)
            return dict(step="login")
        with self.lock:
            entry=self.entries.get(key)
        if not entry or entry[0]<=time.monotonic():
            raise CloudError("Sesja wygasła. Zaloguj się ponownie.")
        _,region,kind,value=entry
        if action=="verify" and kind in ("email","tfa"):
            code=string(data.get("code"),8)
            if not re.fullmatch("[0-9]{6,8}",code):
                raise CloudError("Wpisz kod weryfikacyjny.")
            if kind=="email":
                result=exchange(region,LOGIN,dict(account=value,code=code))
            else:
                result=exchange(region,TFA,dict(tfaKey=value,tfaCode=code))
            auth=self.authorize(region,result)
            self.forget(key)
            return auth
        if kind!="ready":
            raise CloudError("Najpierw potwierdź logowanie.")
        if action=="devices":
            rows=exchange(region,DEVICES,token=value).get("devices")
            if not isinstance(rows,list):
                raise CloudError("Nie udało się odczytać drukarek.")
            return dict(devices=[project(d,("dev_id","name","dev_product_name")) for d in rows
                        if isinstance(d,dict) and isinstance(d.get("dev_id"),str) and d["dev_id"]])
        if action=="tasks":
            serial=string(data.get("serial"),80)
            offset=data.get("offset",0)
            if type(offset) is not int or not 0<=offset<=10000 or offset%PAGE:
                raise CloudError("Sprawdź stronę historii.")
            result=exchange(region,f"{TASKS}?limit={PAGE}&offset={offset}",token=value)
            rows=result.get("hits")
            if not isinstance(rows,list):
                raise CloudError("Nie udało się odczytać historii.")
            tasks=task_list(rows[:PAGE],serial)
            with self.lock:
                if self.entries.get(key)!=entry or entry[0]<=time.monotonic():
                    raise CloudError("Sesja wygasła.")
                page={}
                for item in tasks:
                    if item["status"]==2:
                        receipt=secrets.token_urlsafe(24)
                        item["receipt"]=receipt
                        page[receipt]=json.loads(json.dumps(item))
                self.pages[key]=page
            return dict(tasks=tasks,more=len(rows)>=PAGE and offset<10000)
        raise CloudError("Nieznana operacja Cloud.")


account=Account()


def request(body):
    try:
        data=json.loads(body)
        if not isinstance(data,dict) or len(body)>8192:
            raise ValueError()
        return json.dumps(account.call(data),allow_nan=False)
    except CloudError as error:
        return json.dumps(dict(error=str(error)))
    except (OSError,ValueError,TypeError,HTTPException,CookieError,RecursionError,OverflowError):
        return json.dumps(dict(error="Sprawdź sieć, certyfikat serwera i dostępność Bambu Cloud."))
