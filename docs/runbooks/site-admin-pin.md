# The site admin's PIN

The site admin's account has a PIN of 6 to 12 digits; every other account has exactly four.
A member who forgets theirs is reset from the admin console. Nobody can do that for the site
admin, so this page is the way back. It was added by Batch 303.

Everything here is done by the owner, by hand, in a terminal on the owner's Mac. An agent
never runs it, and never asks for the PIN.

## When to use it

- The site admin's PIN is forgotten, and no phone or browser is still signed in with it.
- Or production has been rolled back to an API from before Batch 303 (see below).

If a phone is still signed in and the PIN is known, change it in Settings instead. If the
account is only locked, wait fifteen minutes: the lock ends by itself.

## Set a new PIN

1. Be on an up-to-date `main` that production is running, with a clean tree. The command uses
   this checkout's code.
2. Run it in a terminal of your own:

   ```bash
   /Users/craigrobinson/the-coupon/scripts/recover-site-admin-pin.sh
   ```

3. Type the new PIN, then type it again. Neither shows. It refuses fewer than 6 digits, more
   than 12, and the ones the app calls too common.
4. It prints `Done` and how many signed-in sessions it ended.
5. On the sign-in screen tap **My PIN is longer than 4 digits** and sign in.

What it does, in one transaction: sets the PIN on the one active site admin, clears the
lockout, signs every device out, and writes the same audit row as choosing a PIN after a
reset. The app then shows that account "A new PIN was chosen" once.

What it never does: print a name, a PIN, a hash or an address, or take any of them on the
command line. If it says `Nothing was changed`, nothing was. If it says `Failed`, try the new
PIN before running it again.

It refuses when there is not exactly one active site admin. That is not something to work
round: find out why first.

How it reaches production: `railway run --no-local` with production's explicit ids supplies
the settings to this one process, and the database address is pointed at the London session
pooler in memory (`docs/launch/L4_PRODUCTION_INFRASTRUCTURE.md`, "Connection modes").

## If the API is rolled back past Batch 303

There is no database change to undo: Batch 303 has no migration, and the older API reads the
stored PIN correctly. The one thing it cannot do is accept more than four digits at sign-in.
Members are unaffected. For the site admin:

1. **Before rolling back**, open the app on a phone where the site admin is signed in and leave
   it signed in. Sessions already open keep working on the older API, for up to 30 days of use.
2. After the rollback, admin work carries on from that phone.
3. Only if no session is left, set a four-digit PIN for the time being:

   ```bash
   /Users/craigrobinson/the-coupon/scripts/recover-site-admin-pin.sh --after-rollback
   ```

   Run it from a checkout that has this page, not from the rolled-back commit.
4. When the newer API is back, the app asks that account for a longer PIN before anything else
   opens. If step 3 was not needed, the longer PIN still works and nothing is asked.

Rolling back only the web needs nothing: an older web app shows four boxes, so stay signed in,
or put the web forward again before signing in.
