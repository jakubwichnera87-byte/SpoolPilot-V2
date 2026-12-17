package dev.spoolpilot.v2;

import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.Arrays;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** Local Python bridge only. No WebView interface exposes the key or plaintext. */
public final class LanKey {
    private static final String ALIAS="spoolpilot.v2.lan.1";

    public static synchronized String apply(String data, boolean encrypt) throws Exception {
        KeyStore store=KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        SecretKey key=(SecretKey)store.getKey(ALIAS,null);
        if(key==null && encrypt) {
            KeyGenerator generator=KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,"AndroidKeyStore");
            generator.init(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256).build());
            key=generator.generateKey();
        }
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        if(encrypt) {
            cipher.init(Cipher.ENCRYPT_MODE,key);
            byte[] nonce=cipher.getIV();
            if(nonce.length!=12) throw new IllegalStateException();
            byte[] body=cipher.doFinal(data.getBytes(StandardCharsets.US_ASCII));
            byte[] result=Arrays.copyOf(nonce,12+body.length);
            System.arraycopy(body,0,result,12,body.length);
            return Base64.encodeToString(result,Base64.NO_WRAP);
        }
        byte[] raw=Base64.decode(data,Base64.NO_WRAP);
        if(raw.length<28) throw new IllegalArgumentException();
        cipher.init(Cipher.DECRYPT_MODE,key,new GCMParameterSpec(128,raw,0,12));
        return new String(cipher.doFinal(raw,12,raw.length-12),StandardCharsets.US_ASCII);
    }
}
