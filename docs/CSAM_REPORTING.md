# If you find child sexual abuse material on LANTERN

The operator's procedure for apparent child sexual abuse material (CSAM): what to
do, in order, the day you find it. A short version sits in the app under
**Admin › Safety › If you find child sexual abuse material**.

> Not legal advice. This follows US federal law as of December 2026. Have a lawyer
> confirm what applies to you, especially if you or your users are outside the US.

---

## Do this now, before you ever need it

**Register LANTERN with NCMEC's CyberTipline** at <https://esp.ncmec.org/registration>.
Providers must give NCMEC their contact details (18 U.S.C. § 2258A(a)(1)(B)(i)), and a
registered provider account is how you file reports. Approval takes time, so don't wait
for an incident. Keep the login somewhere safe (not in this repo).

---

## The day you find it

### 1. Don't copy it
Don't download, screenshot, copy, forward, email or "save for evidence" the material,
not even to yourself. Look only as far as you need to know what it is. The law protects
handling it to **report** it (§ 2258B); it doesn't protect copies.

### 2. Stop it spreading, and delete nothing
- **Suspend the account:** Admin › Testers › ⏸. That signs the user out.
- **Hide anything public:** unpublish a community card, or remove a shared image from
  view. Move files rather than delete them (step 4).
- **Don't tell the user** what you found or that you're reporting them. It can tip off
  a suspect. Suspend, and say nothing more.

### 3. Report it to the CyberTipline the same day
Go to <https://report.cybertip.org> (signed in with LANTERN's registered account). The law
says "as soon as reasonably possible" after you know (§ 2258A(a)(1)(A)). A proposed
amendment introduced on 10 December 2026, Senate Amendment 7060 to H.R. 1520, would add a
hard 60-day deadline and fines. Reporting the same day meets any version.

Include what you have:
- **What:** a description, and the files themselves (upload them in the report form,
  straight from the server if you can).
- **Where:** the story, character or community-card id, and file names under
  `/opt/lantern/data/…`.
- **When:** when it was created or uploaded (file times, story timestamps).
- **Who:** username, user id, email if you have one, and IP addresses with timestamps
  from the web server logs (Caddy).
- **How you found it:** a user report, an age review, an admin check.

Write down the **CyberTipline report number** they give you.

**AI-generated or drawn images count.** Computer-generated sexual images of minors can be
illegal (18 U.S.C. §§ 2256(8)(B), 1466A), and NCMEC takes reports of them. Treat them
exactly like photos. **Text-only fiction** isn't "child pornography" under § 2258A, but it
breaks LANTERN's rules: remove it and close the account. If a story describes abusing a
**real** child, or someone trying to meet or contact a minor, report it too: online
enticement and child sex trafficking are reportable (§ 2258A(a)(2)).

### 4. Keep what you reported for one year, locked away
Filing a report counts as a request to **preserve its contents for 1 year** (§ 2258A(h),
as amended by the REPORT Act of 2024), along with related files that give context. Keep
them secure, with access limited to what's necessary.

On the VPS:
```bash
sudo mkdir -p /root/preservation/<report-number>
sudo chmod 700 /root/preservation /root/preservation/<report-number>
sudo mv <the files> /root/preservation/<report-number>/
```
Note that LANTERN's daily backups rotate after 14 days, so they don't count as preservation.
Set a reminder for **one year after the report date** to delete the folder, unless law
enforcement asks you to keep it longer.

### 5. Is a child in danger right now?
If anything suggests a child is in immediate danger (someone abusing a real child, or a
meeting being arranged), **call 911** (or the local emergency number) first, then report.

### 6. Keep a private log
Outside the app (not in this repo): when you found it, what you did and when, the
CyberTipline report number, where the preserved copy is, and the delete-by date. Share
the material only with NCMEC or law enforcement (§ 2258A(g)(4)), and answer any
legal process they send.

---

## What LANTERN already does on its own

- **Rules in every story:** every AI instruction says all characters are adults, with
  no sexual content involving minors and no real people.
- **Characters and personas:** under-18 ages are refused, and minor-sexualising wording
  is blocked before a card is saved or shared.
- **Images:**
  - prompts that are minor-coded or name real people are refused and logged;
  - every person is framed as an adult;
  - the pod's CLIP check discards any image it scores as likely showing a minor before
    it's sent back, so a blocked image is never stored. It's a strong filter, not a
    guarantee, which is why this procedure exists.
- **Age signals:** an account that says it, or the character it plays, is under 18 is
  limited to non-sexual stories, with image tools paused. It waits in **Admin › Safety ›
  Age reviews** until you clear it, keep it restricted or suspend it.

## Outside the US

If you or the people involved are elsewhere, that country's law also applies. Most
countries have a hotline in the INHOPE network (<https://www.inhope.org>), and the UK
has the Internet Watch Foundation (<https://report.iwf.org.uk>).
