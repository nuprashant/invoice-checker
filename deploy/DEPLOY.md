# Deploying the invoice checker

Run these on the Ubuntu server as user `ubuntu`, in this order, unless a step says otherwise.
nginx won't start until the certificate and password file exist, so they come first.

`203.0.113.10` is an example. Replace it with your server's IP address everywhere.

## 1. Before you start

The project must be in `/home/ubuntu/invoice-checker`, with its environment made there. A `.venv`
copied from another computer won't work.

```bash
# Go to the project; every later step assumes you are here.
cd /home/ubuntu/invoice-checker
# Install the exact locked packages into .venv. Needs the internet, this once.
uv sync --locked --no-dev
# Check that Streamlit is there.
.venv/bin/streamlit version
```

`extracted.json` isn't in git, so copy it over. Run this **on your own computer**, in the project
folder:

```bash
# Copy the extracted invoice data to the server.
scp extracted.json ubuntu@203.0.113.10:/home/ubuntu/invoice-checker/
```

The page needs no Anthropic API key. Only `extract.py` does, so don't put the key on the server
unless you'll run `extract.py` there.

In your cloud provider's firewall, allow ports 80 and 443 in, only from your own addresses if you
can. Don't open 8501.

## 2. Install nginx and htpasswd

```bash
# Refresh the package list.
sudo apt update
# apache2-utils provides the htpasswd command. It doesn't install the Apache server.
sudo apt install -y nginx apache2-utils
```

## 3. Install the app service

```bash
# Copy the service file to where systemd looks for it.
sudo install -m 644 deploy/invoice-checker.service /etc/systemd/system/invoice-checker.service
# Make systemd read the new file.
sudo systemctl daemon-reload
# Start on every boot.
sudo systemctl enable invoice-checker
# Start now, or restart if it was already running.
sudo systemctl restart invoice-checker
# Should say "active (running)".
systemctl status invoice-checker --no-pager
# Should print "ok". If not, wait a few seconds and try again.
curl http://127.0.0.1:8501/_stcore/health
```

## 4. Make a self-signed certificate

```bash
# Make a key and a certificate valid for 365 days. -nodes leaves the key without a passphrase, so
# nginx can start by itself. For a domain name, use DNS:your.domain in place of IP:203.0.113.10.
sudo openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
  -keyout /etc/ssl/private/invoice.key \
  -out /etc/ssl/certs/invoice.crt \
  -subj "/CN=203.0.113.10" \
  -addext "subjectAltName=IP:203.0.113.10"
# Let only root read the key.
sudo chmod 600 /etc/ssl/private/invoice.key
# Show the fingerprint, to compare with the one in the browser's warning.
sudo openssl x509 -in /etc/ssl/certs/invoice.crt -noout -fingerprint -sha256
```

Browsers will warn about this certificate because no authority signed it. Before continuing past
the warning, check that the certificate's SHA-256 fingerprint matches the one printed above.

It expires after 365 days. To renew it, run this step again, then `sudo systemctl reload nginx`.

## 5. Create the password

```bash
# Make an empty password file that only root and nginx can read. This erases an existing one.
sudo install -m 640 -o root -g www-data /dev/null /etc/nginx/.htpasswd
# Add the user "reviewer". Type the password at the prompt, twice; it isn't shown.
# -B stores it as a bcrypt hash.
sudo htpasswd -B /etc/nginx/.htpasswd reviewer
```

Don't use htpasswd's `-b` option: it takes the password in the command, which saves it in your
shell history.

To add someone or change a password later, run only the second command, with their user name.

## 6. Install the nginx site

```bash
# Copy the site file to nginx's list of available sites.
sudo install -m 644 deploy/invoice.nginx /etc/nginx/sites-available/invoice
# Turn it on.
sudo ln -sf /etc/nginx/sites-available/invoice /etc/nginx/sites-enabled/invoice
# Turn off nginx's welcome page, which claims the same default port 80.
sudo rm -f /etc/nginx/sites-enabled/default
# Start nginx on every boot.
sudo systemctl enable nginx
# Check the configuration and, only if it is valid, restart nginx with it.
sudo nginx -t && sudo systemctl restart nginx
```

If the server's own firewall is on (`sudo ufw status` says "active"), let web traffic in:

```bash
# Allow ports 80 and 443.
sudo ufw allow 'Nginx Full'
```

## 7. Check it

```bash
# Should show 301 and a Location starting with https://
curl -I http://127.0.0.1/
# Should show 401: no password was given. -k accepts the self-signed certificate.
curl -kI https://127.0.0.1/
# Should show 127.0.0.1:8501, not 0.0.0.0:8501 or *:8501.
ss -ltn 'sport = :8501'
```

Then open `https://203.0.113.10/` in a browser, sign in as `reviewer`, and check that the invoice
table appears. If the page stays blank or keeps loading, the websocket isn't getting through; try
another browser, then look at the logs.

## Later

```bash
# The app's last 50 log lines.
sudo journalctl -u invoice-checker -n 50 --no-pager
# nginx's last 50 errors.
sudo tail -n 50 /var/log/nginx/error.log
# Restart the app after changing its code.
sudo systemctl restart invoice-checker
```

After new `extracted.json` data, just reload the page. After changing a file in `deploy/`, repeat
step 3 or step 6.
