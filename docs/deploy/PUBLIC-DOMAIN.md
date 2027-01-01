# Serving Sakha at https://access.sakha.dev

The host nginx (not in Docker) takes all outside traffic and passes it to Sakha on `127.0.0.1:8765`. The Sakha container publishes only on 127.0.0.1. These steps are for the owner; nothing here is done for you.

## 1. DNS

At the DNS provider for `sakha.dev`, add an A record: name `access`, value `88.222.241.72`. Check it with `dig +short access.sakha.dev` (it must print that address).

## 2. Put the nginx files in place (as root on the VPS)

```
cp docs/deploy/nginx-sakha-proxy.conf /etc/nginx/snippets/sakha-proxy.conf
cp docs/deploy/nginx-access.conf /etc/nginx/sites-available/access.sakha.dev
mkdir -p /var/www/certbot
```

## 3. Certificate

The site file names the certificate, which does not exist yet, so get it first on port 80 only:

```
certbot certonly --webroot -w /var/www/certbot -d access.sakha.dev
```

## 4. Enable and reload

```
ln -s /etc/nginx/sites-available/access.sakha.dev /etc/nginx/sites-enabled/
nginx -t
systemctl reload nginx
```

Open ports 80 and 443 in the VPS firewall. Do not open 8765.

## 5. Tell Sakha its public address

On the console of the container (this setting cannot be changed from a phone, the web interface or chat):

```
docker exec -it agentos-server agentos config set server.public_url https://access.sakha.dev
```

Restart the container so the server reads it: `docker restart agentos-server`.

## 6. Check

Open https://access.sakha.dev, pair a browser with a code from the console, and approve one request. The audit log names the device (PLAN PRX-7).

With `public_url` set, Sakha accepts the host `access.sakha.dev` as well as its own address, expects form posts from `https://access.sakha.dev`, and marks the cookie `Secure`. It ignores `X-Forwarded-*` headers.

## Known limit

Because Sakha ignores forwarded headers, every request from the internet reaches it from the proxy's own address. Sakha's bad-code counter (the 429 after repeated wrong pairing codes or tokens) is therefore shared by everyone, so a stranger who sends bad codes can lock the owner out for a while. The per-address rate limit in nginx (`limit_req` on the pairing and sign-in paths) is the only per-visitor brake. Trusting `X-Real-IP` from the proxy would fix this but is a change to decision P-1 and waits for the owner.
