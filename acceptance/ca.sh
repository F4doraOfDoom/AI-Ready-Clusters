set -eu
umask 077
mkdir -p /etc/samba/tls
cd /etc/samba/tls
openssl req -x509 -newkey rsa:2048 -nodes -subj '/CN=Disposable AD test root' -days 10 -keyout ca.key -out ca.crt 2>/dev/null
openssl req -newkey rsa:2048 -nodes -subj '/CN=dc.pilot.test' -keyout dc.key -out dc.csr 2>/dev/null
printf 'subjectAltName=DNS:dc.ad-test.svc,DNS:dc.ad-test.svc.cluster.local,DNS:dc.pilot.test\nextendedKeyUsage=serverAuth\nbasicConstraints=CA:FALSE\n' > ext
openssl x509 -req -in dc.csr -CA ca.crt -CAkey ca.key -CAcreateserial -days 7 -extfile ext -out dc.crt 2>/dev/null
openssl verify -verify_hostname dc.ad-test.svc -CAfile ca.crt dc.crt
