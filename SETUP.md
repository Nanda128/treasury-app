# Treasury receipts: setup

Two pieces:

1. **Nextcloud** at `https://nextcloud.nanda.biz` stores every file.
2. **Treasury receipts** at `https://receipts.nanda.biz` (any subdomain works) is a small web app. People log in with Discord and submit a receipt. The bot posts it to a Discord channel with **Approve** and **Deny** buttons, and the files move between folders in Nextcloud:

```
Treasury/Receipts/Un-Expensed   new, waiting for approval
Treasury/Receipts/Expensed      approved
Treasury/Receipts/Denied        denied (set FOLDER_DENIED=Un-Expensed to leave them where they are)
```

Each receipt is saved as `2026-11-30_Paid_By_42p50_Description.pdf`, and an optional `..._Proof.png` sits beside it. Each form collects the date of purchase, who paid, a reason, an amount, the receipt (a PDF or photo) and an optional proof of payment.

---

## 1. DNS

Both subdomains need an **A record pointing to 195.201.142.80** (the Dokploy server). The bare nanda.biz points to the web hosting, so check this first:

```
nslookup nextcloud.nanda.biz
nslookup receipts.nanda.biz
```

## 2. Nextcloud on Dokploy

1. In Dokploy, open your project, choose **Create Service > Template**, and pick **Nextcloud**. It runs Nextcloud 33 with MariaDB, Redis and a cron container.
2. Before the first deploy, open the service's **General > Compose** editor. Under the `nextcloud:` service's `environment:` list, add these lines below the existing `MYSQL_*` lines. The template sets them only as variables, and its compose file never passes them into the container:
   ```yaml
         - NEXTCLOUD_TRUSTED_DOMAINS=nextcloud.nanda.biz
         - OVERWRITEPROTOCOL=https
         - OVERWRITECLIURL=https://nextcloud.nanda.biz
         - TRUSTED_PROXIES=10.0.0.0/8 172.16.0.0/12 192.168.0.0/16
         - REDIS_HOST=nextcloud_redis
         - PHP_UPLOAD_LIMIT=1G
   ```
3. Open **Domains** and set the host to `nextcloud.nanda.biz`, port `80`, HTTPS on, certificate Let's Encrypt.
4. Click **Deploy** and wait about a minute. Then open https://nextcloud.nanda.biz and create your admin account. The database details are already filled in.
5. Optional tidy-up from the Dokploy **Terminal** tab of the `nextcloud` container:
   ```sh
   su -s /bin/sh www-data -c "php occ db:add-missing-indices"
   su -s /bin/sh www-data -c "php occ config:system:set default_phone_region --value=IE"
   su -s /bin/sh www-data -c "php occ config:system:set maintenance_window_start --type=integer --value=1"
   ```

### Service account for the app

1. As admin, go to **Users > New account**, create the user `treasury`, and give it a strong password.
2. Log in as `treasury`. Go to **Personal settings > Security > Devices & sessions**, then **Create new app password**. Name it "receipts app" and copy the password.
3. The app creates `Treasury/Receipts/...` on first start. To see the files as admin (or as other treasurers), log in as `treasury` and share the `Treasury` folder with them.

## 3. Discord application

1. Go to https://discord.com/developers/applications, choose **New Application**, and name it "Treasury".
2. **OAuth2** page:
   - Copy the **Client ID**.
   - **Reset Secret** and copy the **Client Secret**.
   - Under **Redirects**, add `https://receipts.nanda.biz/callback`.
3. **Bot** page: **Reset Token** and copy the token. No privileged intents are needed.
4. Invite the bot to your server. Replace `CLIENT_ID` in this link and open it:
   `https://discord.com/oauth2/authorize?client_id=CLIENT_ID&scope=bot&permissions=117760`
   That grants View Channel, Send Messages, Embed Links, Attach Files and Read Message History.
5. In Discord, turn on **User Settings > Advanced > Developer Mode**. Then right-click to copy these IDs:
   - the **server** ID
   - the approvals **channel** ID (make sure the bot can see it)
   - optionally, a **Treasurer role** ID. Only members with that role can approve or deny. Without it, approvers need the Manage Server permission.

## 4. Deploy the receipts app

Dokploy builds it from a Git repository. Copy this whole `treasury/` folder into a new private repo, for example `Nanda128/treasury`, and push it yourself. Then:

1. In Dokploy, choose **Create Service > Compose**, set the provider to **GitHub**, pick the repo and branch, and leave the compose path as `./docker-compose.yml`.
2. In the **Environment** tab, paste `.env.example` and fill in every value. Generate `SECRET_KEY` with `openssl rand -hex 32`.
3. Open **Domains** and set the host to `receipts.nanda.biz`, service `treasury`, port `8000`, HTTPS on, certificate Let's Encrypt.
4. Click **Deploy**. Check the logs for `Discord bot logged in as Treasury#...`.

## 5. Test

1. Open https://receipts.nanda.biz, log in with Discord, and submit a test receipt with a PDF.
2. The file should appear in Nextcloud under `Treasury/Receipts/Un-Expensed`, and a message with buttons should appear in the channel.
3. Click **Approve**. The file moves to `Expensed`, the message turns green and loses its buttons, and the submitter gets a DM. **Deny** asks for an optional reason first.
4. **My receipts** on the site shows each person their submissions and statuses.

## Notes

- **Data:** files live in Nextcloud. The app keeps a small SQLite database (receipt details, status, Discord message ID) in the `treasury_data` volume.
- **Restarts:** buttons keep working after a restart. A receipt that couldn't be posted to Discord, for example while the bot was offline, is posted when the bot next connects.
- **Large files:** files over 10 MB aren't attached to the Discord message. The message still links to the Nextcloud folder.
- **Memory:** Nextcloud plus this app use roughly 600 MB to 1 GB of RAM, which fits alongside ihatemoney and Factorio.
