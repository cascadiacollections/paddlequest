extends PaddleFuzz

## Hostile save files. save_game.gd promises that nothing in it throws and that
## a missing, unreadable or garbled file reads as a fresh start. The regression
## suite pins the handful of shapes someone thought of; this goes looking for
## the ones nobody did, by writing thousands of wrong files and holding the
## loader to the promise for every one of them.

const TMP := "user://fuzz_progress.cfg"

const INT64_MAX := 9223372036854775807
## The first floating-point value too big for an int. int() of anything from
## here up is whatever the CPU makes of it, so no file gets to hand the game
## one: it reads as no score at all.
const INT_RANGE := 9223372036854775808.0
## A file ConfigFile cannot read makes the engine log an error with a
## backtrace on every load, and so does a number too long for its type. At
## thousands of files that is a few hundred thousand lines nobody can read, so
## those cases run with error printing off - which also hides them from GUT.
## These many per seed run with it on regardless, and every case whose file is
## quiet does too, so a script error in the loader still fails the test.
const LOUD_CASES := 12

## What a ConfigFile value slot can be made to hold. Mostly things that parse,
## because a file that fails to parse at all takes the short way out.
const VALUES: Array[String] = [
	"0",
	"1",
	"-1",
	"7",
	"12",
	"2147483647",
	"2147483648",
	"4294967296",
	"9223372036854775807",
	"-9223372036854775808",
	"99999999999999999999999",
	"0.0",
	"3.7",
	"-0.5",
	"1e18",
	"1e19",
	"1e300",
	"1e400",
	"inf",
	"-inf",
	"nan",
	"true",
	"false",
	"null",
	'""',
	'"12"',
	'"true"',
	'"not a number"',
	'&"name"',
	"[1, 2]",
	"[]",
	'{"a": 1}',
	"{}",
	"Vector2(1, 2)",
	"Vector3(0, 1, 2)",
	"Color(1, 0, 0, 1)",
	"PackedByteArray(1, 2)",
	'Object(RefCounted,"script":null)',
	"0x10",
	"1_000",
	"+5",
	"--5",
	"1e",
	"12 13",
	"((((",
	'"unterminated',
	"",
	" ",
]
const SECTIONS: Array[String] = ["progress", "settings", "Progress", "other", "", "pro gress"]
const KEYS: Array[String] = [
	"best_rally", "comfort_vignette", "snap_turn", "seated", "Best_Rally", "best rally", "x", ""
]
## Building blocks for a file that is not a ConfigFile but is made of the
## things one is made of.
const TOKENS: Array[String] = [
	"[", "]", "=", "\n", "\r\n", '"', "\\", ";", "#", " ", "\t", "(", ")", ",", ":", "{", "}"
]


func before_each() -> void:
	_remove()


func after_each() -> void:
	Engine.print_error_messages = true
	_remove()


func _remove() -> void:
	if FileAccess.file_exists(TMP):
		DirAccess.remove_absolute(ProjectSettings.globalize_path(TMP))


func _write_bytes(bytes: PackedByteArray) -> void:
	var file := FileAccess.open(TMP, FileAccess.WRITE)
	file.store_buffer(bytes)
	file.close()


func _value(rng: RandomNumberGenerator) -> String:
	if rng.randf() < 0.2:
		return str(rng.randi_range(-50, 5000))
	return pick(rng, VALUES)


## A file with the right overall shape and the wrong things in it.
func _structured(rng: RandomNumberGenerator) -> String:
	var newline: String = "\r\n" if rng.randf() < 0.1 else "\n"
	var text := "﻿" if rng.randf() < 0.03 else ""
	for s in rng.randi_range(0, 4):
		var section: String = pick(rng, SECTIONS) if rng.randf() < 0.3 else SECTIONS[s % 2]
		if rng.randf() < 0.95:
			text += "[%s]%s" % [section, newline]
		for k in rng.randi_range(0, 5):
			var key: String = pick(rng, KEYS)
			var gap: String = " " if rng.randf() < 0.1 else ""
			text += "%s%s=%s%s%s" % [key, gap, gap, _value(rng), newline]
		if rng.randf() < 0.1:
			text += "; a comment" + newline
		if rng.randf() < 0.3:
			text += newline
	return text


## A file that was fine and then was not: cut short, or with bytes changed,
## dropped, added or repeated, which is what a full disk or a bad flash does.
func _damaged(rng: RandomNumberGenerator, text: String) -> PackedByteArray:
	var bytes := text.to_utf8_buffer()
	if rng.randf() < 0.5 and bytes.size() > 0:
		return bytes.slice(0, rng.randi_range(0, bytes.size() - 1))
	for edit in rng.randi_range(1, 6):
		var at := rng.randi_range(0, maxi(bytes.size() - 1, 0))
		match rng.randi_range(0, 3):
			0:
				if bytes.size() > 0:
					bytes[at] = rng.randi_range(0, 255)
			1:
				if bytes.size() > 0:
					bytes.remove_at(at)
			2:
				bytes.insert(at, rng.randi_range(0, 255))
			3:
				bytes.append_array(bytes.slice(at, at + rng.randi_range(1, 40)))
	return bytes


func _soup(rng: RandomNumberGenerator) -> String:
	var text := ""
	for i in rng.randi_range(0, 60):
		match rng.randi_range(0, 3):
			0:
				text += pick(rng, TOKENS)
			1:
				text += pick(rng, KEYS)
			2:
				text += pick(rng, SECTIONS)
			3:
				text += _value(rng)
	return text


func _hostile_file(rng: RandomNumberGenerator) -> PackedByteArray:
	match rng.randi_range(0, 9):
		0, 1, 2:
			return _structured(rng).to_utf8_buffer()
		3, 4, 5:
			return _damaged(rng, _structured(rng))
		6, 7:
			return _soup(rng).to_utf8_buffer()
		8:
			var noise := PackedByteArray()
			for i in rng.randi_range(0, 300):
				noise.append(rng.randi_range(0, 255))
			return noise
	# Big: a save that something kept appending to. Rare, because it is slow.
	var big := _structured(rng)
	for i in rng.randi_range(200, 2000):
		big += "%s%d=%s\n" % [pick(rng, KEYS), i, _value(rng)]
	return (big + _structured(rng)).to_utf8_buffer()


## Everything the game ever reads out of the file, as it stands.
func _snapshot() -> Dictionary:
	var seen := {"best": SaveGame.load_best(TMP)}
	for key in SaveGame.DEFAULTS:
		seen[key] = SaveGame.load_setting(key, TMP)
	return seen


## What is wrong with a snapshot, or "" if it is something the game can run
## on: a count that is not negative, and a bool for every setting.
func _unusable(seen: Dictionary) -> String:
	if typeof(seen["best"]) != TYPE_INT or seen["best"] < 0:
		return "load_best gave %s" % var_to_str(seen["best"])
	for key in SaveGame.DEFAULTS:
		if typeof(seen[key]) != TYPE_BOOL:
			return "load_setting('%s') gave %s" % [key, var_to_str(seen[key])]
	return ""


## What a file that parses has to read as, worked out from the file rather
## than from save_game.gd: a stored number above zero is the best, a stored
## bool is the setting, and anything else in either slot is as good as absent.
func _expected(config: ConfigFile) -> Dictionary:
	var expected := {"best": 0}
	var stored: Variant = config.get_value(SaveGame.SECTION, SaveGame.BEST_KEY, 0)
	if stored is int and stored > 0:
		expected["best"] = stored
	elif stored is float and stored >= 1.0 and stored < INT_RANGE:
		expected["best"] = int(stored)
	for key in SaveGame.DEFAULTS:
		# The default doubles as "absent": get_value() logs an error if it is
		# given none, and a stored value of another type falls back to it too.
		var setting: Variant = config.get_value(SaveGame.SETTINGS, key, SaveGame.DEFAULTS[key])
		expected[key] = setting if setting is bool else SaveGame.DEFAULTS[key]
	return expected


## Reading a hostile file gives usable values, and the file is not a trap: the
## next score and the next settings change still save and read back. `parsed`
## is the file as ConfigFile read it, or null if it could not.
func _check_file(rng: RandomNumberGenerator, bytes: PackedByteArray, parsed: ConfigFile) -> String:
	var problem := _check_read(bytes, parsed)
	var settings_first := rng.randf() < 0.5
	for turn in 2:
		if problem != "":
			break
		if (turn == 0) == settings_first:
			problem = _check_settings_save(rng, parsed != null)
		else:
			problem = _check_score_save(parsed != null)
	if problem == "" and ConfigFile.new().load(TMP) != OK:
		problem = "the file does not parse even after the game has saved to it"
	return problem


func _check_read(bytes: PackedByteArray, parsed: ConfigFile) -> String:
	var before := _snapshot()
	var problem := _unusable(before)
	if problem != "":
		return problem
	var expected := _expected(parsed if parsed != null else ConfigFile.new())
	for slot in expected:
		if before[slot] != expected[slot]:
			problem = (
				"'%s' read as %s, the file says %s" % [slot, before[slot], expected[slot]]
				if parsed != null
				else "an unreadable file read as %s rather than as a fresh start" % before
			)
	if problem == "" and _snapshot() != before:
		problem = "reading the file twice gave two answers"
	if problem == "" and FileAccess.get_file_as_bytes(TMP) != bytes:
		problem = "reading the file rewrote it"
	return problem


func _check_score_save(parses: bool) -> String:
	var before := _snapshot()
	var best: int = before["best"]
	if best == INT64_MAX:
		var wrote := SaveGame.save_best(best, TMP)
		return "a score that does not beat the stored one was written" if wrote else ""
	if not SaveGame.save_best(best + 1, TMP):
		return "a better score (%d) was not written" % (best + 1)
	var after := _snapshot()
	var problem := ""
	if _unusable(after) != "":
		problem = "after saving a score, " + _unusable(after)
	elif after["best"] != best + 1:
		problem = "saved best %d, read back %d" % [best + 1, after["best"]]
	elif SaveGame.save_best(best, TMP):
		problem = "a worse score overwrote a better one"
	# A file that parsed is one the save must carry over untouched. One that
	# did not is rebuilt from whatever was readable, so only then may a
	# setting change under a score save.
	elif parses:
		for key in SaveGame.DEFAULTS:
			if after[key] != before[key]:
				problem = "saving a score changed '%s'" % key
	return problem


func _check_settings_save(rng: RandomNumberGenerator, parses: bool) -> String:
	var key: String = pick(rng, SaveGame.DEFAULTS.keys())
	var before := _snapshot()
	var flipped: bool = not before[key]
	if not SaveGame.save_setting(key, flipped, TMP):
		return "'%s' was not written" % key
	var after := _snapshot()
	if _unusable(after) != "":
		return "after saving a setting, " + _unusable(after)
	if after[key] != flipped:
		return "saved %s=%s, read back %s" % [key, flipped, after[key]]
	if parses:
		for other in before:
			if other != key and after[other] != before[other]:
				return "saving '%s' changed '%s'" % [key, other]
	elif after["best"] < before["best"]:
		return "saving '%s' lowered the best from %d" % [key, before["best"]]
	return ""


## Printable ASCII as it is and everything else as an escape, so a failure
## message can carry the file that caused it whatever was in it.
func _show(bytes: PackedByteArray) -> String:
	var shown := ""
	for byte in bytes.slice(0, 240):
		shown += char(byte) if byte >= 32 and byte < 127 and byte != 92 else "\\x%02x" % byte
	return shown + ("..." if bytes.size() > 240 else "")


func test_no_save_file_is_a_trap() -> void:
	var replaying := not OS.get_environment("FUZZ_ONLY").is_empty()
	var long_number := RegEx.create_from_string("[0-9]{19}|[eE][+-]?[0-9]{3}")
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(500):
			var rng := case_rng("save_file", fuzz_seed, case)
			var bytes := _hostile_file(rng)
			_write_bytes(bytes)

			Engine.print_error_messages = false
			var parsed := ConfigFile.new()
			if parsed.load(TMP) != OK:
				parsed = null
			var noisy := parsed == null or long_number.search(bytes.get_string_from_utf8()) != null
			Engine.print_error_messages = replaying or case < LOUD_CASES or not noisy
			var problem := _check_file(rng, bytes, parsed)
			Engine.print_error_messages = true

			if problem != "":
				flunk("save_file", fuzz_seed, case, "%s; file was '%s'" % [problem, _show(bytes)])
			if flunked_enough():
				break
	# What ConfigFile and its value parser say about a file they cannot read.
	# Anything else - a script error above all - fails the test.
	forgive_errors(
		[
			"ConfigFile parse error",
			"Cannot represent",
			"Exponent too high",
			"Invalid color code",
			"Cannot get class",
		]
	)
	assert_no_flunks("save_file")


## A long life of ordinary saves against a model of what the file should hold.
func test_saves_agree_with_a_model() -> void:
	var scores: Array = [0, 1, 2, 3, 5, 8, 40, 41, 1000, -1, -7, INT64_MAX, -INT64_MAX - 1]
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(150):
			var rng := case_rng("save_model", fuzz_seed, case)
			_remove()
			var model := SaveGame.DEFAULTS.duplicate()
			model["best"] = 0
			for op in rng.randi_range(1, 25):
				var problem := _model_step(rng, model)
				if problem == "" and _snapshot() != model:
					problem = "file holds %s, expected %s" % [_snapshot(), model]
				if problem != "":
					flunk("save_model", fuzz_seed, case, "step %d: %s" % [op, problem])
					break
			if flunked_enough():
				break
	assert_no_flunks("save_model")


func _model_step(rng: RandomNumberGenerator, model: Dictionary) -> String:
	if rng.randf() < 0.5:
		var score: int = pick(rng, scores_near(rng, model["best"]))
		var wrote := SaveGame.save_best(score, TMP)
		if wrote != (score > model["best"]):
			return "save_best(%d) over %d returned %s" % [score, model["best"], wrote]
		model["best"] = maxi(model["best"], score)
		return ""
	var key: String = pick(rng, SaveGame.DEFAULTS.keys())
	var value := rng.randf() < 0.5
	if not SaveGame.save_setting(key, value, TMP):
		return "save_setting('%s', %s) did not write" % [key, value]
	model[key] = value
	return ""


## Scores around the stored one, where the comparison can go either way, and
## a few from the ends of the range.
func scores_near(rng: RandomNumberGenerator, best: int) -> Array:
	var near: Array = [0, -1, -7, rng.randi_range(1, 60), INT64_MAX, -INT64_MAX - 1, best]
	if best < INT64_MAX:
		near.append(best + 1)
	if best > 0:
		near.append(best - 1)
	return near


## The two refusals save_setting documents: it logs, returns false, and leaves
## the file exactly as it was.
func test_a_refused_setting_leaves_the_file_alone() -> void:
	var wrong: Array = [1, 0, 1.0, "true", null, [], {}, Vector2.ZERO, &"true"]
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(8):
			var rng := case_rng("save_refusal", fuzz_seed, case)
			_write_bytes(_structured(rng).to_utf8_buffer())
			var bytes := FileAccess.get_file_as_bytes(TMP)
			var key: String = pick(rng, SaveGame.DEFAULTS.keys())
			var problem := ""
			if SaveGame.save_setting(key, pick(rng, wrong), TMP):
				problem = "a value of the wrong type was written to '%s'" % key
			elif SaveGame.save_setting(key + "x", true, TMP):
				problem = "an unknown setting was written"
			elif SaveGame.load_setting(key + "x", TMP) != null:
				problem = "an unknown setting read as something"
			elif FileAccess.get_file_as_bytes(TMP) != bytes:
				problem = "a refused write changed the file"
			if problem != "":
				flunk("save_refusal", fuzz_seed, case, problem)
	forgive_errors(["Unknown setting", "wants a", "ConfigFile parse error", "Cannot represent"])
	assert_no_flunks("save_refusal")
