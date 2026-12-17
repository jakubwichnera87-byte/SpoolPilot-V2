import json
import ssl
from unittest import TestCase
from unittest.mock import patch
import bambu
from test_cloud import task


class BambuSession(TestCase):
    def setUp(self):
        session=patch.object(bambu,"account",bambu.Account())
        session.start()
        self.addCleanup(session.stop)
        alarms=patch.object(bambu,"Timer")
        alarms.start()
        self.addCleanup(alarms.stop)

    def call(self,action,**kw):
        raw=bambu.request(json.dumps(dict(action=action,**kw)))
        for secret in ("TOKEN_PRIVATE","PASSWORD_PRIVATE","000123","TFA_PRIVATE","account@example.org"):
            self.assertNotIn(secret,raw)
        return json.loads(raw)

    def login(self,region="global"):
        return self.call("login",region=region,account="account@example.org",password="PASSWORD_PRIVATE")

    @patch("bambu.exchange")
    def test_challenge_filter_pagination_and_logout(self,exchange):
        rows=[dict(task(),id=1234567890123456789,thumbnail="TOKEN_PRIVATE",
                   amsDetailMapping=[dict(weight=45,ams=1,secret="TOKEN_PRIVATE")]),
              dict(task(),deviceId="other"),dict(task(),status=1),dict(task(),status=3)]
        exchange.side_effect=[dict(loginType="verifyCode"),{},dict(accessToken="TOKEN_PRIVATE"),
            dict(devices=[dict(dev_id="PRIVATE123",name="A1",dev_access_code="TOKEN_PRIVATE")]),
            dict(hits=rows)]
        challenge=self.login("cn")
        self.assertEqual(challenge["step"],"email")
        self.assertEqual(exchange.call_args.args,("cn",bambu.EMAIL,dict(email="account@example.org",type="codeLogin")))
        self.assertIn("error",self.call("devices",session=challenge["session"]))
        auth=self.call("verify",session=challenge["session"],code="000123")
        self.assertEqual(exchange.call_args.args,("cn",bambu.LOGIN,dict(account="account@example.org",code="000123")))
        key=auth["session"]
        self.assertEqual(self.call("devices",session=key)["devices"],[dict(dev_id="PRIVATE123",name="A1")])
        history=self.call("tasks",serial="PRIVATE123",session=key,offset=20)
        self.assertEqual([x["status"] for x in history["tasks"]],[2,1])
        self.assertEqual(history["tasks"][0]["id"],"1234567890123456789")
        self.assertTrue(exchange.call_args.args[1].endswith("limit=20&offset=20"))
        self.assertIn("error",self.call("tasks",serial="PRIVATE123",session=key,offset=-1))
        self.call("logout",session=key)
        self.assertIn("error",self.call("devices",session=key))
        self.assertFalse(bambu.account.entries)

    @patch("bambu.HTTPSConnection")
    def test_totp_cookie_and_tls(self,connection):
        client=connection.return_value
        response=client.getresponse.return_value
        response.status=200
        response.read.side_effect=[b'{"tfaKey":"TFA_PRIVATE"}',b'{}',b'{}',b'{"devices":[]}']
        response.getheaders.side_effect=[[("Set-Cookie","bbl_csrf_token=seed; Secure; HttpOnly")],
                                          [("Set-Cookie","token=TOKEN_PRIVATE; Secure; HttpOnly")]]
        challenge=self.login()
        self.assertEqual(challenge["step"],"tfa")
        key=self.call("verify",session=challenge["session"],code="000123")["session"]
        self.assertEqual([c.args[0] for c in connection.call_args_list],["api.bambulab.com","bambulab.com","bambulab.com"])
        request=client.request.call_args_list
        self.assertEqual(request[1].args[:2],("GET","/api/csrf"))
        self.assertEqual(request[2].args[:2],("POST","/api/sign-in/tfa"))
        self.assertEqual(request[2].args[3]["Cookie"],"bbl_csrf_token=seed")
        self.assertEqual(request[2].args[3]["x-bbl-csrf-token"],"seed")
        self.assertNotIn("Authorization",request[2].args[3])
        tls=connection.call_args.kwargs["context"]
        self.assertTrue(tls.check_hostname)
        self.assertEqual(tls.verify_mode,ssl.CERT_REQUIRED)
        self.assertEqual(client.request.call_args.args[1],bambu.TFA)
        self.assertEqual(self.call("devices",session=key),dict(devices=[]))
        self.assertEqual(client.request.call_args.args[3]["Authorization"],"Bearer TOKEN_PRIVATE")
        with patch("bambu.time.monotonic",return_value=float("inf")):
            self.assertIn("error",self.call("devices",session=key))

    @patch("bambu.HTTPSConnection")
    def test_fixed_hosts_no_redirect_or_error_leak(self,connection):
        self.assertIn("error",self.login("https://example.org"))
        connection.assert_not_called()
        response=connection.return_value.getresponse.return_value
        response.status=302
        self.assertIn("error",self.login())
        self.assertEqual(connection.call_count,1)
        response.status=200
        response.read.side_effect=[b"x"*(bambu.LIMIT+1),OSError("TOKEN_PRIVATE"),b'{"error":"PASSWORD_PRIVATE"}']
        for _ in range(3):
            self.assertIn("error",self.login())
        self.assertFalse(bambu.account.entries)

    @patch("bambu.exchange")
    def test_passwordless_and_failed_delivery(self,exchange):
        exchange.side_effect=[{"success":False},{},{"accessToken":"TOKEN_PRIVATE"}]
        request=dict(region="global",account="account@example.org")
        self.assertIn("error",self.call("email",**request))
        self.assertFalse(bambu.account.entries)
        key=self.call("email",**request)["session"]
        self.assertEqual(exchange.call_args.args,("global",bambu.EMAIL,{"email":request["account"],"type":"codeLogin"}))
        self.assertEqual(self.call("verify",session=key,code="000123")["step"],"ready")

    @patch("bambu.HTTPSConnection")
    def test_missing_csrf_never_submits_totp(self,connection):
        response=connection.return_value.getresponse.return_value
        response.status=200
        response.read.side_effect=[b'{"tfaKey":"TFA_PRIVATE"}',b'{}']
        response.getheaders.return_value=[]
        key=self.login("cn")["session"]
        self.assertIn("error",self.call("verify",session=key,code="000123"))
        self.assertEqual(connection.call_args.args[0],"bambulab.cn")
        self.assertEqual(connection.return_value.request.call_count,2)
        self.assertEqual(connection.return_value.request.call_args.args[:2],("GET","/api/csrf"))

    @patch("bambu.exchange")
    def test_live_only_uses_bound_device_and_fixed_region(self,exchange):
        import base64
        serial="TESTABC"
        raw=base64.urlsafe_b64encode(b'{"username":"u_999"}').decode().strip("=")
        for region,host in (("global","us.mqtt.bambulab.com"),("cn","cn.mqtt.bambulab.com")):
            for token in ("TOKEN_PRIVATE","fake."+raw+".signature"):
                key=bambu.account.store(region,"ready",token)["session"]
                exchange.side_effect=[{"devices":[]},{"devices":[{"dev_id":serial}]},{"uid":999}]
                with self.assertRaises(bambu.CloudError):
                    bambu.account.broker(key,serial)
                self.assertEqual(bambu.account.broker(key,serial),(host,"u_999",token))
                self.call("logout",session=key)
                with self.assertRaises(bambu.CloudError):
                    bambu.account.broker(key,serial)
