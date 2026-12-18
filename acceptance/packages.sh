set -eu
export DEBIAN_FRONTEND=noninteractive
apt-get -y --no-install-recommends install samba-ad-dc=2:4.22.11+dfsg-0+deb13u3 samba-ad-provision ldap-utils openssl >/tmp/install 2>&1 || { tail -8 /tmp/install; exit 1; }
samba --version
