set -eu
cp /srv/ad/etc/smb.conf /etc/samba/smb.conf
sed -i '/^\[global\]/a\  server services = ldap\n  tls enabled = yes\n  tls keyfile = /etc/samba/tls/dc.key\n  tls certfile = /etc/samba/tls/dc.crt\n  tls cafile = /etc/samba/tls/ca.crt\n  ldap server require strong auth = yes\n  log level = 0' /etc/samba/smb.conf
samba -D -M single
