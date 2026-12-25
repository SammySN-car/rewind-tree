# Bundled game

**Libbet and the Magic Floor** v0.08, in `libbet/libbet.gb`, unmodified.

- Program: copyright 2018, 2024 Damian Yerrick
- Concept ("Magic Floor"): copyright 2002, 2012 Martin Korth
- Licence: zlib, in `libbet/LICENSE.txt`
- Source: <https://github.com/pinobatch/libbet>
- Download: <https://github.com/pinobatch/libbet/releases/download/v0.08/libbet.gb>
- SHA-256: `3607412031c8287cf878299ce96e581e85b852dde703806343b95576fa3ff1a9`

This is the only copy in the repository. `pyproject.toml` puts the game and its licence
into the installed package as `rewind_tree/libbet/`.

## Not bundled: Big2Small

Needed only for the Big2Small study and its tests, which skip without it. Save it as
`big2small/big2small.gb` here; git ignores it. If you installed the package without `-e`,
save it as `roms/big2small/big2small.gb` in the folder you work in.

- Author: Matthew D. Steele
- Licence: GPL-3.0-or-later, so it is kept out of this MIT repository
- Source: <https://github.com/mdsteele/big2small>
- Download (v1.0.0): <https://github.com/mdsteele/big2small/releases/download/v1.0.0/big2small.gb>
- SHA-256: `59c096333f93c12c8eb25a5fcffa2be15001abcd5d20b9a82c2bc2dae7e625b2`

## Your own games

[The player](../README.md#play-your-own-games-on-your-computer) lists the games in this
folder; git ignores them. Game Boy and GBA games are listed by their file name. To give one
a better title, put it in `names.json` here, by the code in its header:
`{"ABCE": "My Game"}`. Git ignores that file too.

No commercial games belong in this repository.
