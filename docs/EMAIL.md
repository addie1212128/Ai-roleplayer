# Replying by email from the admin pages

Admin › Messages, the full inbox (`/inbox`) and removal requests (Admin › Safety) each
have a ✉ Reply button. It opens a form; **Send** emails your reply from the server,
with the person's message quoted underneath, and keeps a copy on the message.

Until a mail account is set up, Send is greyed out and the form offers
**Open in Gmail** instead, with the same reply filled in.

**No phone handy for the app password yet?** Add just this line to `/etc/lantern.env`
and restart (step 3 below shows how):

```
LANTERN_SMTP_USER=your.address@gmail.com
```

Open in Gmail then opens the reply in that account, not whichever Google account your
browser uses first, so a reply can't go out from your personal address by mistake.
Add the other three lines once you have the app password.

Replies can only go to the address on the message or request you're answering.
You can't type in another one.

## Set it up (Gmail)

1. **Pick the address replies come from.** People will see it. If you'd rather not show
   your personal address, make a separate Gmail account just for LANTERN.
2. **Make an app password** for that account. Google doesn't let other programs sign in
   with your normal password:
   - Google Account › Security › turn on **2-Step Verification** (if it isn't on).
   - Then Google Account › Security › 2-Step Verification › **App passwords**, or search
     "App passwords" in your Google Account. Name it `LANTERN`, and copy the
     16-letter password it shows (the spaces don't matter).
3. **Put it on the server**, in `/etc/lantern.env` (never in the repo):

   ```
   ssh root@<your server's address>
   nano /etc/lantern.env
   ```

   Add these four lines with your address and app password, then save (Ctrl+O, Enter)
   and close (Ctrl+X):

   ```
   LANTERN_SMTP_HOST=smtp.gmail.com
   LANTERN_SMTP_PORT=587
   LANTERN_SMTP_USER=your.address@gmail.com
   LANTERN_SMTP_PASSWORD=yourapppassword
   ```

   Keep the file private, then restart LANTERN:

   ```
   chmod 600 /etc/lantern.env
   systemctl restart lantern
   ```

4. **Check it.** In Admin › Messages, press ✉ on a message: the form should say
   "Sends from your.address@gmail.com". To test, send yourself a message through the
   contact form with your own address, then reply to it.

Optional: `LANTERN_MAIL_FROM="LANTERN Help <your.address@gmail.com>"` changes the name
people see (the default is "LANTERN"). Keep the quotes.

## If it doesn't send

The form shows the mail server's reason:

- **"refused the sign-in"**: the app password is wrong, or 2-Step Verification is off.
  Make a new app password and replace the line.
- **"Couldn't reach the mail server"**: some servers block outgoing mail on port 587.
  Set `LANTERN_SMTP_PORT=465` and restart.
- **"The mail server refused that address"**: the address on the message doesn't
  accept mail. Reply another way.

Any other mail provider works too: use its SMTP host, port (587 or 465), username and
password. Mail is only ever sent encrypted.
