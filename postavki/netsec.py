# Учёт Mobiline West. © 2025–2026 ООО «Mobiline West». Все права защищены.
# Копирование, распространение и изменение без письменного разрешения правообладателя запрещены (LICENSE.txt).
"""Защищённый доступ для телефонов и входа по Face ID / Windows Hello.

1. Собственный удостоверяющий центр (certs/ca.crt) и сертификат сервера — для адреса https://<имя>:8443.
   Сертификат центра один раз устанавливается на телефоны и компьютеры (ссылка /ca.crt).
2. Имя сервера в сети «uchet.local» (mDNS / Bonjour) — iPhone и Windows находят сервер по имени без настройки роутера.
   Вход по Face ID (WebAuthn) работает только по имени, не по IP-адресу.
3. Проверка ключей WebAuthn (passkey): регистрация устройства и вход по подписи (ES256, RS256).
Нужна библиотека cryptography (ставит установщик сервера). Без неё сервер работает, но без HTTPS и Face ID.
"""
import base64
import datetime
import hashlib
import ipaddress
import json
import os
import socket
import struct
import threading
import time
from pathlib import Path

try:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    HAVE_CRYPTO = True
except Exception:  # noqa: BLE001
    HAVE_CRYPTO = False

MDNS_NAME = "uchet.local"


def b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s):
    s = str(s or "")
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


# ---------------------------------------------------------------- адреса компьютера
def local_ips():
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:                                              # адрес, через который идёт трафик в локальную сеть
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return sorted(i for i in ips if not i.startswith(("127.", "169.254.")))


def host_names(extra=()):
    hn = socket.gethostname().lower()
    names = [MDNS_NAME, hn, hn + ".local", "localhost"] + [x.strip().lower() for x in extra if x and x.strip()]
    out = []
    for n in names:
        if n and n not in out:
            out.append(n)
    return out


# ---------------------------------------------------------------- сертификаты
def _local_only(extra_names=()):
    """Центр сертификации действует только для имён и адресов локальной сети: даже с украденным ключом
    им нельзя подделать чужой сайт."""
    nets = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "169.254.0.0/16", "100.64.0.0/10"]
    nets = [ipaddress.ip_network(n) for n in nets]
    nets += [ipaddress.ip_network(i + "/32") for i in local_ips() if not any(ipaddress.ip_address(i) in n for n in nets)]
    host = socket.gethostname().lower()
    names, ips = ["local", "localhost"] + ([host] if host.isascii() else []), []
    for n in (x.strip().lower() for x in extra_names if x and x.strip()):
        try:
            ips.append(ipaddress.ip_network(n + "/32"))
        except ValueError:
            if n.isascii():
                names.append(n)
    return x509.NameConstraints([x509.DNSName(n) for n in dict.fromkeys(names)] + [x509.IPAddress(n) for n in nets + ips], None)


def _permitted(ca, names, ips):
    """Имена и адреса, которые этот центр вправе удостоверять: (имена, адреса, отброшенные)."""
    ascii_names = [n for n in names if n.isascii()]
    dropped = [n for n in names if not n.isascii()]
    try:
        allowed = ca.extensions.get_extension_for_class(x509.NameConstraints).value.permitted_subtrees or []
    except x509.ExtensionNotFound:                       # центр прежней версии без ограничений
        return ascii_names, ips, dropped
    doms = [a.value for a in allowed if isinstance(a, x509.DNSName)]
    nets = [a.value for a in allowed if isinstance(a, x509.IPAddress)]
    ok_names = [n for n in ascii_names if any(n == d or n.endswith("." + d) for d in doms)]
    ok_ips = [i for i in ips if any(ipaddress.ip_address(i) in n for n in nets)]
    return ok_names, ok_ips, dropped + [x for x in ascii_names + ips if x not in ok_names + ok_ips]


def ensure_certs(cdir, extra_names=()):
    """Создаёт (или обновляет при смене имён/адресов) центр сертификации и сертификат сервера. Возвращает (crt, key) или None."""
    if not HAVE_CRYPTO:
        return None
    cdir = Path(cdir)
    cdir.mkdir(parents=True, exist_ok=True)
    ca_crt, ca_key, crt, key, meta = (cdir / n for n in ("ca.crt", "ca.key", "server.crt", "server.key", "server.json"))
    now = datetime.datetime.now(datetime.timezone.utc)
    if not (ca_crt.exists() and ca_key.exists()):
        k = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"Uchet Mobiline West CA ({socket.gethostname()})"),
                          x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Mobiline West")])
        c = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key())
             .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
             .not_valid_after(now + datetime.timedelta(days=3650))
             .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
             .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, content_commitment=False,
                                          key_encipherment=False, data_encipherment=False, key_agreement=False,
                                          encipher_only=False, decipher_only=False), critical=True)
             .add_extension(x509.SubjectKeyIdentifier.from_public_key(k.public_key()), critical=False)
             .add_extension(_local_only(extra_names), critical=True)
             .sign(k, hashes.SHA256()))
        ca_key.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        ca_crt.write_bytes(c.public_bytes(serialization.Encoding.PEM))
        for f in (crt, key, meta):
            f.unlink(missing_ok=True)
    names, ips = host_names(extra_names), local_ips() + ["127.0.0.1"]
    want = {"names": names, "ips": ips}
    try:
        old = json.loads(meta.read_text("utf-8"))
        cur = x509.load_pem_x509_certificate(crt.read_bytes())
        if old == want and cur.not_valid_after_utc - now > datetime.timedelta(days=30) and key.exists():
            return str(crt), str(key)
    except Exception:  # noqa: BLE001
        pass
    ca = x509.load_pem_x509_certificate(ca_crt.read_bytes())
    # имя вне разрешённых центром (новое имя компьютера, внешний адрес) сделало бы недействительным весь сертификат
    names, ips, dropped = _permitted(ca, names, ips)
    if dropped:
        print("Не добавлены в сертификат (вне локальной сети):", ", ".join(dropped), flush=True)
    cak = serialization.load_pem_private_key(ca_key.read_bytes(), None)
    k = ec.generate_private_key(ec.SECP256R1())
    san = [x509.DNSName(n) for n in names] + [x509.IPAddress(ipaddress.ip_address(i)) for i in ips]
    c = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, names[0])]))
         .issuer_name(ca.subject).public_key(k.public_key()).serial_number(x509.random_serial_number())
         .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=800))  # iOS: не больше 825 дней
         .add_extension(x509.SubjectAlternativeName(san), critical=False)
         .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
         .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
         .add_extension(x509.KeyUsage(digital_signature=True, key_encipherment=False, content_commitment=False, data_encipherment=False,
                                      key_agreement=True, key_cert_sign=False, crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
         .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(cak.public_key()), critical=False)
         .sign(cak, hashes.SHA256()))
    key.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    crt.write_bytes(c.public_bytes(serialization.Encoding.PEM) + ca_crt.read_bytes())
    meta.write_text(json.dumps(want), "utf-8")
    return str(crt), str(key)


def ca_der(cdir):
    p = Path(cdir) / "ca.crt"
    if not (HAVE_CRYPTO and p.exists()):
        return None
    return x509.load_pem_x509_certificate(p.read_bytes()).public_bytes(serialization.Encoding.DER)


# ---------------------------------------------------------------- mDNS: отвечаем на «uchet.local»
def _dns_name(data, off):
    labels, jumped, end = [], False, off
    for _ in range(64):
        n = data[off]
        if n == 0:
            off += 1
            break
        if n & 0xC0 == 0xC0:
            if not jumped:
                end = off + 2
            off = ((n & 0x3F) << 8) | data[off + 1]
            jumped = True
            continue
        labels.append(data[off + 1:off + 1 + n].decode("utf-8", "replace"))
        off += 1 + n
    return ".".join(labels).lower(), (end if jumped else off)


def mdns_loop(names=(MDNS_NAME,), log=print):
    names = {n.lower() for n in names}
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("", 5353))
        for ip in local_ips() or ["0.0.0.0"]:
            try:
                s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton("224.0.0.251") + socket.inet_aton(ip))
            except OSError:
                pass
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
    except OSError as e:
        log("mDNS (имя", MDNS_NAME + ") не запущен:", e)
        return
    log("Имя в сети:", ", ".join(sorted(names)))
    while True:
        try:
            data, addr = s.recvfrom(9000)
            if len(data) < 12:
                continue
            qid, flags, qd = struct.unpack(">HHH", data[:6])
            if flags & 0x8000:                        # это ответ, не вопрос
                continue
            off, asks = 12, []
            for _ in range(qd):
                name, off = _dns_name(data, off)
                qtype, qclass = struct.unpack(">HH", data[off:off + 4])
                off += 4
                if name in names and qtype in (1, 255):
                    asks.append((name, qclass & 0x8000))
            if not asks:
                continue
            ips = local_ips()
            ip = next((i for i in ips if i.rsplit(".", 1)[0] == addr[0].rsplit(".", 1)[0]), ips[0] if ips else None)
            if not ip:
                continue
            name, unicast = asks[0]
            qn = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"
            ans = qn + struct.pack(">HHIH", 1, 0x8001, 120, 4) + socket.inet_aton(ip)
            legacy = addr[1] != 5353                  # обычный DNS-запрос с произвольного порта: отвечаем ему напрямую с вопросом
            if legacy:
                pkt = struct.pack(">HHHHHH", qid, 0x8400, 1, 1, 0, 0) + qn + struct.pack(">HH", 1, 1) + ans
                s.sendto(pkt, addr)
            else:
                pkt = struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 0) + ans
                s.sendto(pkt, addr if unicast else ("224.0.0.251", 5353))
        except Exception:  # noqa: BLE001
            time.sleep(0.2)


def start_mdns(log=print, extra=()):
    threading.Thread(target=mdns_loop, args=((MDNS_NAME, *extra), log), daemon=True).start()


# ---------------------------------------------------------------- CBOR (для ключей WebAuthn)
def cbor(data, off=0):
    ib = data[off]
    mt, ai = ib >> 5, ib & 31
    off += 1
    if ai < 24:
        val = ai
    elif ai in (24, 25, 26, 27):
        n = 1 << (ai - 24)
        val = int.from_bytes(data[off:off + n], "big")
        off += n
    else:
        raise ValueError("CBOR: неподдерживаемая длина")
    if mt == 0:
        return val, off
    if mt == 1:
        return -1 - val, off
    if mt == 2:
        return bytes(data[off:off + val]), off + val
    if mt == 3:
        return data[off:off + val].decode("utf-8"), off + val
    if mt == 4:
        out = []
        for _ in range(val):
            x, off = cbor(data, off)
            out.append(x)
        return out, off
    if mt == 5:
        out = {}
        for _ in range(val):
            k, off = cbor(data, off)
            v, off = cbor(data, off)
            out[k] = v
        return out, off
    if mt == 7:
        return {20: False, 21: True, 22: None}.get(ai), off
    raise ValueError("CBOR: неподдерживаемый тип")


# ---------------------------------------------------------------- WebAuthn
class WebAuthnError(Exception):
    pass


def _check_client(client_json_b64, typ, challenge, origin_ok):
    raw = unb64u(client_json_b64)
    c = json.loads(raw)
    if c.get("type") != typ:
        raise WebAuthnError("Неверный тип ответа устройства")
    if c.get("challenge") != challenge:
        raise WebAuthnError("Запрос устарел — попробуйте ещё раз")
    origin = c.get("origin", "")
    if not origin_ok(origin):
        raise WebAuthnError("Адрес программы не совпадает: " + origin)
    return raw, origin


def _rp_id(origin):
    from urllib.parse import urlparse
    return (urlparse(origin).hostname or "").lower()


def _auth_data(ad, rp_id):
    if len(ad) < 37:
        raise WebAuthnError("Короткие данные устройства")
    if ad[:32] != hashlib.sha256(rp_id.encode()).digest():
        raise WebAuthnError("Ключ создан для другого адреса")
    flags = ad[32]
    if not flags & 0x01:
        raise WebAuthnError("Нет подтверждения присутствия")
    if not flags & 0x04:
        raise WebAuthnError("Устройство не проверило Face ID / отпечаток / PIN")
    return flags, int.from_bytes(ad[33:37], "big")


def register_finish(cred, challenge, origin_ok):
    """cred: {id, clientDataJSON, attestationObject} (base64url). Возвращает dict ключа для хранения."""
    if not HAVE_CRYPTO:
        raise WebAuthnError("На сервере не установлена библиотека cryptography")
    _, origin = _check_client(cred.get("clientDataJSON"), "webauthn.create", challenge, origin_ok)
    att, _ = cbor(unb64u(cred.get("attestationObject")))
    ad = att.get("authData") or b""
    rp = _rp_id(origin)
    flags, count = _auth_data(ad, rp)
    if not flags & 0x40:
        raise WebAuthnError("Устройство не передало ключ")
    clen = int.from_bytes(ad[53:55], "big")
    cid = ad[55:55 + clen]
    cose, _ = cbor(ad, 55 + clen)
    _pubkey(cose)                                     # проверим, что ключ понятен
    if b64u(cid) != cred.get("id"):
        raise WebAuthnError("Идентификатор ключа не совпадает")
    return {"id": b64u(cid), "cose": b64u(ad[55 + clen:]), "count": count, "rp": rp, "alg": cose.get(3)}


def _pubkey(cose):
    kty, alg = cose.get(1), cose.get(3)
    if kty == 2 and alg == -7:
        return "es256", ec.EllipticCurvePublicNumbers(int.from_bytes(cose[-2], "big"), int.from_bytes(cose[-3], "big"), ec.SECP256R1()).public_key()
    if kty == 3 and alg == -257:
        return "rs256", rsa.RSAPublicNumbers(int.from_bytes(cose[-2], "big"), int.from_bytes(cose[-1], "big")).public_key()
    raise WebAuthnError(f"Неподдерживаемый тип ключа (kty={kty}, alg={alg})")


def login_finish(cred, stored, challenge, origin_ok):
    """cred: {id, clientDataJSON, authenticatorData, signature}. stored: ключ из register_finish. Возвращает новый счётчик."""
    if not HAVE_CRYPTO:
        raise WebAuthnError("На сервере не установлена библиотека cryptography")
    raw, origin = _check_client(cred.get("clientDataJSON"), "webauthn.get", challenge, origin_ok)
    ad = unb64u(cred.get("authenticatorData"))
    rp = _rp_id(origin)
    if rp != stored.get("rp"):
        raise WebAuthnError("Ключ зарегистрирован для адреса " + str(stored.get("rp")))
    _, count = _auth_data(ad, rp)
    cose, _ = cbor(unb64u(stored["cose"]))
    kind, pub = _pubkey(cose)
    msg = ad + hashlib.sha256(raw).digest()
    sig = unb64u(cred.get("signature"))
    try:
        if kind == "es256":
            pub.verify(sig, msg, ec.ECDSA(hashes.SHA256()))
        else:
            pub.verify(sig, msg, padding.PKCS1v15(), hashes.SHA256())
    except Exception as e:  # noqa: BLE001
        raise WebAuthnError("Подпись устройства не прошла проверку") from e
    if count and stored.get("count") and count <= stored["count"]:
        raise WebAuthnError("Ключ мог быть скопирован (счётчик не растёт) — удалите и добавьте устройство заново")
    return count


def new_challenge():
    return b64u(os.urandom(32))
