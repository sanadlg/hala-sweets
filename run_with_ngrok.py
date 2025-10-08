from threading import Thread
from pyngrok import ngrok
from app import create_app  # <-- استدعاء الدالة بدلاً من متغير app

PORT = 5000

# إنشاء التطبيق
app = create_app()

# دالة لتشغيل Flask
def start_flask():
    app.run(host="0.0.0.0", port=PORT, debug=False)

# تشغيل Flask في Thread
flask_thread = Thread(target=start_flask, daemon=True)
flask_thread.start()

# افتح نفق ngrok
public_url = ngrok.connect(PORT, "http").public_url
print(" * ngrok tunnel is running. Public URL:", public_url)
print(" * افتح الرابط من الهاتف لتشغيل موقعك فورًا")

# ابق البرنامج شغال
try:
    import time
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    print("Shutting down ngrok tunnel...")
    ngrok.disconnect(public_url)
    ngrok.kill()
