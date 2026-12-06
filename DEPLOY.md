# تشغيل النظام على الشبكة أو على سيرفر

قبل أي تشغيل على الشبكة **غيّر كلمات المرور**. الموقع يرفض العمل على الشبكة بالكلمة التجريبية.

    python3 set_password.py admin
    python3 set_password.py staff
    python3 set_password.py hospital

## الطريقة 1: نفس شبكة الواي فاي (الأسهل للعرض)
جهازك يكون هو السيرفر، والباقون يفتحون الموقع من موبايلاتهم أو حواسيبهم.

1. اعرف عنوان جهازك (ماك): `ipconfig getifaddr en0` — مثال: `192.168.1.20`
2. شغّل الموقع (استبدل العنوان بعنوانك):

       BLOODBANK_HOST=0.0.0.0 BLOODBANK_ALLOWED_HOSTS=192.168.1.20 python3 app.py

3. يفتحون: `http://192.168.1.20:8000`

الاتصال هنا غير مشفر، فاستخدمه على شبكة موثوقة وببيانات تجريبية فقط.

على ويندوز (cmd): `ipconfig` لمعرفة العنوان، ثم:

    set PYTHONUTF8=1
    set BLOODBANK_HOST=0.0.0.0
    set BLOODBANK_ALLOWED_HOSTS=192.168.1.20
    python app.py

## الطريقة 2: سيرفر على الإنترنت (Ubuntu + دومين)
تحتاج سيرفر (VPS) ودومين يشير إلى عنوانه. في الأمثلة: `bank.example.com`.

1. انسخ مجلد المشروع إلى السيرفر:

       scp -r bloodbank user@SERVER_IP:/tmp/

2. على السيرفر:

       sudo apt update && sudo apt install -y python3 caddy
       sudo useradd --system --home /opt/bloodbank bloodbank
       sudo mv /tmp/bloodbank /opt/bloodbank
       sudo chown -R bloodbank: /opt/bloodbank
       cd /opt/bloodbank
       sudo -u bloodbank python3 set_password.py admin
       sudo -u bloodbank python3 set_password.py staff
       sudo -u bloodbank python3 set_password.py hospital

   إذا لم يجد `apt` حزمة caddy، اتبع طريقة التنصيب من موقعها caddyserver.com.

3. ملف الخدمة `/etc/systemd/system/bloodbank.service`:

       [Unit]
       Description=Blood bank site
       After=network.target

       [Service]
       User=bloodbank
       WorkingDirectory=/opt/bloodbank
       Environment=BLOODBANK_ALLOWED_HOSTS=bank.example.com
       Environment=BLOODBANK_HTTPS=1
       Environment=PYTHONUTF8=1
       ExecStart=/usr/bin/python3 app.py
       Restart=always

       [Install]
       WantedBy=multi-user.target

4. ملف `/etc/caddy/Caddyfile` (يوفر HTTPS تلقائيا):

       bank.example.com {
           reverse_proxy 127.0.0.1:8000
       }

5. التشغيل:

       sudo systemctl daemon-reload
       sudo systemctl enable --now bloodbank
       sudo systemctl restart caddy

## ملاحظات
- **النسخ الاحتياطي:** `sqlite3 data/bloodbank.db ".backup backup.db"`
- التسجيل كمتبرع مفتوح لأي شخص يصل إلى الموقع.
- هذا مشروع دراسي. لا تدخل فيه بيانات صحية حقيقية قبل مراجعة أمنية، فالخادم المستخدم بسيط وغير مخصص للإنتاج.
