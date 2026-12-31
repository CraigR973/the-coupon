# The payments service's own database login, and a read-only one

Batch 211. The payments service signs in to the database with the API's login, which can
read and change everything. Migration 036 sets out what two narrower logins may do; this page
is how the owner makes them and moves the payments service over. **Only the owner does this**,
and no password is ever pasted into a chat, a file or a commit.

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

1. In a password manager, generate two passwords of 40 letters and digits (no symbols: they go
   inside a web address).
2. In Supabase, open the project, then SQL Editor, and run this with each password in place:

   ```sql
   CREATE ROLE payments_login LOGIN PASSWORD '<payments password>' IN ROLE coupon_payments;
   CREATE ROLE checks_login LOGIN PASSWORD '<checks password>' IN ROLE coupon_readonly;
   ```

3. Delete the query from the editor's list afterwards. Supabase keeps a log of statements like
   these that only people in the project can open.

## 2. Write the payments address

Copy the API's current `DATABASE_URL` from Railway into the password manager, and change two
things in it, nothing else:

- the user, from `postgres.<project>` to `payments_login.<project>` (the part after the dot stays);
- the password, to the payments one.

It still starts `postgresql+asyncpg://`.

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

- **Changing a password:** `ALTER ROLE payments_login PASSWORD '<new one>';`, then update the
  variable. For no gap at all, make `payments_login_2` the same way, move to it, and drop the old one.
- **Taking a login away:** `DROP ROLE checks_login;`.
- **A restore onto a new server** has neither login: do steps 1 to 4 again.
- **A new table or column** is seen by neither login until a migration says so. The tests fail
  until the read-only one is decided, and `tests/test_payments_login.py` runs the payments
  service through its own login on every gate.
