---
name: dress-me-up
description: Drive the dress-me-up app by script (wardrobes, items, outfits, 3D renders, body, friends) with bin/dress-me-up-ctl.py instead of clicking through the UI. Use to set up data, check a backend feature end to end, wait for a render or download it.
---

# dress-me-up-ctl

One command per line over the API (what the mobile app calls for every action). Python standard library, no install. The API must be running (`docker compose -f app/infra/compose/compose.yaml up -d`; renders also need `renderer`, photos `worker`).

```bash
python bin/dress-me-up-ctl.py login someone@test.io   # DRESS_ME_UP_PASSWORD or a prompt; the token lasts 30 min
python bin/dress-me-up-ctl.py state                   # one command
python bin/dress-me-up-ctl.py -f script.txt           # a script; -f - reads stdin
```

Server: `DRESS_ME_UP_API`, else the last login's, else `localhost:<API_PORT of app/infra/compose/.env>`. Exit codes: 0 ok, 1 stopped at an error (`error at line N (<line>): <reason>`), 2 API not reachable.

Never ask for the password in chat or put it on a command line. Use a throwaway `@test.io` account; never change `admin@test.io`'s own body.

## Commands

`help` prints them all with their options:

- account: `login` `logout` `state` `profile`
- `wardrobes`, `wardrobe <w>` | `new` `rename` `delete` `leave` `share` `unshare`
- `items [w]`, `item <i>` | `new` `set` `put` `take` `delete`; `types` (families, `+n` = more kinds) or `types <word>` (`types turtle`, `types knit`) for `type=`
- `outfits [w]`, `outfit <o>` | `new` `set` `wear` `strip` `layer` `save` `delete`
- `body` | `set` `measure` `restore` `delete`
- `friends`, `friend add|accept|decline|remove <email>`, `feed`
- `wait outfit <o>` | `wait item <i>` | `wait body`, then `[seconds]` (default 300)

Names match by exact name or id, else by the unique start of one. Quote spaces. `#` starts a comment.

## Example

```
item new "White tee" photo="C:\photos\tee.jpg" wardrobe="Test wardrobe" type=t_shirt
wait item "White tee"
outfit new Friday items="White tee,Jeans" wardrobe="Test wardrobe" body=male pose=walk
outfit layer Friday "White tee" tucked=yes
wait outfit Friday
outfit save Friday image friday.webp
```

Not covered (UI only): dragging garments (`fit_adjust`), the free-canvas layout, account creation and deletion.

New feature → add its command, `help` line, a line here and a test in `bin/test_ctl.py` (`python bin/test_ctl.py`, no stack needed).
