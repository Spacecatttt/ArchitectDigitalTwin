#!/bin/sh
# Навчальний центр сертифікації: корінь, брокер і клієнти (взаємний TLS),
# а також ключі HMAC пристроїв (якщо їх ще немає).
# Запуск з кореня репозиторію: sh security/pki.sh
# Закриті ключі (*.key) і ключі HMAC у Git не потрапляють (.gitignore).
set -e
export MSYS_NO_PATHCONV=1            # Git Bash: не перетворювати -subj на шлях
ROOT=$(pwd)
mkdir -p platform/certs && cd platform/certs

key() {   # закритий ключ RSA 2048 у форматі PKCS#8 (такий приймає з’єднання Ditto)
  openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 \
    -out "$1.key" 2>/dev/null
}

issue() { # issue <файл> <CN> <розширення>: сертифікат, підписаний CA
  key "$1"
  openssl req -new -key "$1.key" -subj "/O=PZKS lab/CN=$2" -out "$1.csr"
  printf '%s\n' "$3" > ext.cnf
  openssl x509 -req -in "$1.csr" -CA ca.crt -CAkey ca.key \
    -CAcreateserial -sha256 -days 365 -extfile ext.cnf -out "$1.crt" 2>/dev/null
}

key ca
openssl req -x509 -new -key ca.key -sha256 -days 365 \
  -subj "/O=PZKS lab/CN=dt-lab-ca" -out ca.crt \
  -addext "basicConstraints=critical,CA:TRUE" \
  -addext "keyUsage=critical,keyCertSign,cRLSign"

# Брокер: ім’я в мережі Docker (mosquitto), localhost і 127.0.0.1 —
# клієнти стенда підключаються до 127.0.0.1 (у Windows localhost спершу йде на ::1)
issue server mosquitto "subjectAltName=DNS:mosquitto,DNS:localhost,IP:127.0.0.1
extendedKeyUsage=serverAuth"

# Клієнти: два верстати (шлюзи), перевіряльник і з’єднання платформи Ditto
for name in cnc-1 cnc-2 verifier ditto; do
  issue "$name" "$name" "extendedKeyUsage=clientAuth"
done
rm -f ./*.csr ext.cnf

# Брокер у контейнері працює від іншого користувача й не прочитає ключ
# з правами 600 — навчальна конфігурація (залишковий ризик у threat-model.md)
chmod 644 server.key

# Ключі HMAC-SHA-256 пристроїв: 32 випадкові байти, спільні для шлюзу й перевіряльника
cd "$ROOT" && mkdir -p security/keys
for name in cnc-1 cnc-2; do
  [ -f "security/keys/$name.key" ] || openssl rand -hex 32 > "security/keys/$name.key"
done
echo "Сертифікати: platform/certs; ключі HMAC: security/keys"
