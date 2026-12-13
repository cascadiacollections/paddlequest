class_name SaveGame
extends RefCounted

## Persisted progress. Small enough that ConfigFile is the right tool: it is
## text, it is diffable if anyone ever needs to look, and it fails soft.
##
## Nothing here is allowed to throw. A save file is the one piece of state the
## player did not consent to and cannot repair, so a missing, unreadable or
## garbled one reads as a fresh start rather than an error - losing a high
## score is a disappointment, refusing to launch is a bug report.

const PATH := "user://progress.cfg"
const SECTION := "progress"
const BEST_KEY := "best_rally"
const SETTINGS := "settings"
## 2^63, the first float past the end of the int range.
const INT_END := 9223372036854775808.0

## Comfort defaults are the comfortable ones. Someone who needs tunnelling
## should not have to discover the menu before they can play without feeling
## ill; someone who does not need it can turn it off in a few seconds.
const DEFAULTS := {
	"comfort_vignette": true,
	"snap_turn": true,
	"seated": false,
}

## Where the functions below read and write when they are not given a path.
## Always PATH in the game. The test suite points it at a throwaway file, so
## a test run never reads or rewrites the player's real progress.
static var active_path := PATH


## Best rally ever recorded, or 0 if there is nothing usable on disk.
static func load_best(path: String = "") -> int:
	path = _resolve(path)
	var config := ConfigFile.new()
	if config.load(path) != OK:
		# Absent on a first run, unreadable if the file was truncated or is
		# not ConfigFile at all. Both mean the same thing to us.
		return 0

	var stored: Variant = config.get_value(SECTION, BEST_KEY, 0)
	# A hand-edited file can put anything here, including a string or a
	# dictionary. Anything that is not a sane count is not a high score.
	if not (stored is int or stored is float):
		return 0
	# Nor is a float with no int to turn into: inf, nan, 1e30. What int()
	# makes of one is left to the CPU - a negative number on x86, the largest
	# int there is on the ARM in a headset, and that as a high score can be
	# neither beaten nor overwritten.
	if stored is float and not absf(stored) < INT_END:
		return 0
	var best := int(stored)
	return best if best > 0 else 0


## Write `best` if it beats what is already stored. Returns whether it wrote.
static func save_best(best: int, path: String = "") -> bool:
	path = _resolve(path)
	if best <= load_best(path):
		return false

	var config := ConfigFile.new()
	# Load first so an unrelated key added later is not dropped on the way
	# through. A failure here is fine: we are about to write the file anyway.
	config.load(path)
	config.set_value(SECTION, BEST_KEY, best)
	if config.save(path) != OK:
		push_warning("Could not write %s; the high score will not persist." % path)
		return false
	return true


## A stored setting, or its default if absent or the wrong type. Unknown keys
## return null rather than guessing, so a typo shows up as a crash in the
## caller instead of as a silently wrong default.
static func load_setting(key: String, path: String = "") -> Variant:
	path = _resolve(path)
	if not DEFAULTS.has(key):
		push_error("Unknown setting '%s'" % key)
		return null

	var fallback: Variant = DEFAULTS[key]
	var config := ConfigFile.new()
	if config.load(path) != OK:
		return fallback

	var stored: Variant = config.get_value(SETTINGS, key, fallback)
	if typeof(stored) != typeof(fallback):
		return fallback
	return stored


## Returns whether it wrote. Loads first so the high score and the other
## settings survive.
static func save_setting(key: String, value: Variant, path: String = "") -> bool:
	path = _resolve(path)
	if not DEFAULTS.has(key):
		push_error("Unknown setting '%s'" % key)
		return false
	if typeof(value) != typeof(DEFAULTS[key]):
		push_error("Setting '%s' wants a %s" % [key, type_string(typeof(DEFAULTS[key]))])
		return false

	var config := ConfigFile.new()
	config.load(path)
	config.set_value(SETTINGS, key, value)
	if config.save(path) != OK:
		push_warning("Could not write %s; the setting will not persist." % path)
		return false
	return true


static func _resolve(path: String) -> String:
	return active_path if path.is_empty() else path
