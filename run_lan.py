import os
import subprocess
import socket
from app import create_app  # دالة إنشاء التطبيق

PORT = 5000

# إنشاء التطبيق
app = create_app()

# فتح البورت في الفايروول (ويندوز)
try:
    subprocess.run([
        "netsh", "advfirewall", "firewall", "add", "rule",
        f"name=Flask{PORT}", "dir=in", "action=allow", "protocol=TCP", f"localport={PORT}"
    ], check=True)
    print(f"✅ البورت {PORT} مفتوح في الفايروول.")
except Exception as e:
    print(f"⚠️ لم أستطع فتح البورت {PORT} في الفايروول: {e}")

# طباعة IP الداخلي للرابط
hostname = socket.gethostname()
local_ip = socket.gethostbyname(hostname)
print(f"🌐 افتح الموقع على الهاتف باستخدام الرابط التالي (على نفس الواي‑فاي):")
print(f"http://{local_ip}:{PORT}")

# تشغيل Flask مباشرة في Main Thread
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT, debug=True)
