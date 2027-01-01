# The payments service's own database login, and a read-only one

Batch 211. The payments service signs in to the database with the API's login, which can
read and change everything. Migration 036 sets out what two narrower logins may do; this page
is how the owner makes them and moves the payments service over (done on 1 Jan 2027). **Only
the owner does this**, and no password is ever pasted into a chat, a file or a commit.

| Login | Belongs to | Can |
| --- | --- | --- |
| `payments_login` | `coupon_payments` | read the league links, members, payer names and ledger it needs; add money that came from Monzo; keep the Monzo connection and pots |
| `checks_login` | `coupon_readonly` | read every table except PIN hashes, session and push keys, Monzo tokens, invite tokens and join codes; change nothing |

## Before you start

- Migration 036 is live on both services: `/api/v1/health/ready` and the payments `/health/ready`
  answer 200.
- Monzo is connected and reading (Admin → Payments shows a read in the last few minutes).
- It is midweek, and not within an hour of a round locking. Allow 15 minutes.

## 1. Make the two logins

The owner did this on 1 Jan 2027 with a script that stays on their Mac, outside this
repository. It makes the passwords, shows them to nobody, does steps 1 to 4 and puts the old
address back if any of them fails. By hand:

1. In Supabase, open the project, then SQL Editor, and run this. It holds no password:

   ```sql
   CREATE ROLE payments_login LOGIN IN ROLE coupon_payments;
   CREATE ROLE checks_login LOGIN IN ROLE coupon_readonly;
   ```

2. In a password manager, generate a password of 40 letters and digits for each (no symbols:
   they go inside a web address).
3. Set each one with a database client's own password command (`\password payments_login` in
   `psql`), which sends only the scrambled form. **Never write a password inside a statement**:
   the server logs every `CREATE ROLE` and `ALTER ROLE` in full.

## 2. Write the payments address

Copy the API's current `DATABASE_URL` from Railway into the password manager, and change two
things in it, nothing else:

- the user, from `postgres` to `payments_login`. The address goes straight to the database, so
  the user has no project code after a dot; only Supabase's pooler wants that;
- the password, to the payments one.

It still starts `postgresql+asyncpg://` and keeps its ending.

## 3. Move the payments service

1. In Railway, open the `payments` service, then Variables. `DATABASE_URL` there reads
   `${{api.DATABASE_URL}}`. Replace it with the new address, and seal it.
2. Deploy the change. The service checks the database before it starts, so a wrong address or
   password fails the deployment and the old one keeps running.

Leave the `api` service's own `DATABASE_URL` alone.

## 4. Check it

- The payments `/health/ready` answers 200.
- Admin → Payments shows a Monzo read later than the deployment, within ten minutes.
- In Supabase's SQL Editor, this lists `payments_login`:

  ```sql
  SELECT DISTINCT usename FROM pg_stat_activity WHERE usename LIKE '%_login';
  ```

- The next real payment turns up on its own.

## Going back

Set the `payments` service's `DATABASE_URL` back to `${{api.DATABASE_URL}}` and deploy. Nothing
else changed, so nothing else has to be undone.

If Admin → Payments says Monzo is failing after the move, go back first and look afterwards: a
payment read late is only late, because every read starts from the last complete one.

## Later

- **Changing a password:** set it the way step 1 does, then update the variable and deploy.
  For no gap at all, make `payments_login_2` the same way, move to it, and drop the old one.
- **The read-only login's password** was thrown away when it was made. Set a new one before
  its first use.
- **If the API's address ever changes** (a new server, say), the payments one no longer follows it:
  change both.
- **Taking a login away:** `DROP ROLE checks_login;`.
- **A restore onto a new server** has neither login: do steps 1 to 4 again.
- **A new table or column** is seen by neither login until a migration says so. The tests fail
  until the read-only one is decided, and `tests/test_payments_login.py` runs the payments
  service through its own login on every gate.
