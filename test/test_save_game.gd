extends GutTest

## A save file is the one piece of state the player did not consent to and
## cannot repair by hand, so every failure path here has to read as "fresh
## start" rather than throw. Losing a high score is a disappointment;
## refusing to launch is a bug report.

const SaveGameScript := preload("res://scripts/save_game.gd")

const TMP := "user://test_progress.cfg"


func before_each() -> void:
	_remove()


func after_each() -> void:
	_remove()


func _remove() -> void:
	if FileAccess.file_exists(TMP):
		DirAccess.remove_absolute(ProjectSettings.globalize_path(TMP))


func _write(contents: String) -> void:
	var file := FileAccess.open(TMP, FileAccess.WRITE)
	assert_not_null(file, "should be able to write the fixture")
	file.store_string(contents)
	file.close()


## Binary rather than text, for the "this is not a config file" case.
## GDScript has no \x escape, so the bytes go in as bytes.
func _write_bytes(bytes: PackedByteArray) -> void:
	var file := FileAccess.open(TMP, FileAccess.WRITE)
	assert_not_null(file, "should be able to write the fixture")
	file.store_buffer(bytes)
	file.close()


func test_a_missing_file_reads_as_zero() -> void:
	assert_eq(SaveGameScript.load_best(TMP), 0, "a first run has no high score")


func test_a_score_survives_a_round_trip() -> void:
	assert_true(SaveGameScript.save_best(12, TMP), "a first score should be written")
	assert_eq(SaveGameScript.load_best(TMP), 12, "the score should come back")


func test_a_worse_score_does_not_overwrite_a_better_one() -> void:
	SaveGameScript.save_best(12, TMP)
	assert_false(SaveGameScript.save_best(5, TMP), "a worse score should not be written")
	assert_eq(SaveGameScript.load_best(TMP), 12, "the better score should survive")


func test_an_equal_score_is_not_rewritten() -> void:
	SaveGameScript.save_best(12, TMP)
	assert_false(SaveGameScript.save_best(12, TMP), "matching the record is not beating it")


func test_a_garbled_file_reads_as_zero() -> void:
	_write_bytes(PackedByteArray([0x00, 0x01, 0xFF, 0xFE, 0x7F, 0x00, 0x42]))
	assert_eq(SaveGameScript.load_best(TMP), 0, "an unparseable file should read as a fresh start")


func test_a_file_of_the_wrong_shape_reads_as_zero() -> void:
	# Valid ConfigFile, wrong type in the slot - what a hand edit produces.
	_write('[progress]\nbest_rally="not a number"\n')
	assert_eq(SaveGameScript.load_best(TMP), 0, "a non-numeric score is not a score")


func test_a_negative_score_reads_as_zero() -> void:
	_write("[progress]\nbest_rally=-5\n")
	assert_eq(SaveGameScript.load_best(TMP), 0, "a negative rally count is not a score")


func test_a_score_too_big_to_be_a_count_reads_as_zero() -> void:
	# Turned up while writing the model for fuzz_save_game.gd: there is no
	# single right answer for int(inf), so the model could not say what these
	# files should read as. On the x86 this suite runs on the conversion
	# comes out negative and they read as 0 with or without the check in
	# load_best(); on ARM it saturates, and the file would read as a best of
	# 9223372036854775807 that no rally beats and save_best() never replaces.
	for stored in ["inf", "-inf", "nan", "1e30", "-1e30", "9223372036854775808.0"]:
		_write("[progress]\nbest_rally=%s\n" % stored)
		assert_eq(SaveGameScript.load_best(TMP), 0, "best_rally=%s is not a score" % stored)
		assert_true(SaveGameScript.save_best(1, TMP), "and the next rally replaces it")
		assert_eq(SaveGameScript.load_best(TMP), 1, "with a real one")

	_write("[progress]\nbest_rally=1e18\n")
	assert_eq(SaveGameScript.load_best(TMP), 1000000000000000000, "a float that fits still counts")


func test_saving_keeps_unrelated_keys() -> void:
	# Later settings will live in this file too; writing a score must not
	# drop them.
	_write("[progress]\nbest_rally=3\n\n[settings]\ncomfort_vignette=false\n")
	SaveGameScript.save_best(9, TMP)

	var config := ConfigFile.new()
	assert_eq(config.load(TMP), OK, "the file should still parse")
	assert_eq(config.get_value("settings", "comfort_vignette"), false, "unrelated key kept")
	assert_eq(config.get_value("progress", "best_rally"), 9, "score updated")


func test_the_game_saves_to_the_same_place_as_before() -> void:
	# Moving this would silently reset every player's best and settings.
	assert_eq(SaveGameScript.PATH, "user://progress.cfg", "the shipped save path")


func test_calls_without_a_path_use_the_active_one() -> void:
	var was: String = SaveGameScript.active_path
	SaveGameScript.active_path = TMP
	SaveGameScript.save_best(7)
	SaveGameScript.save_setting("seated", true)
	SaveGameScript.active_path = was

	assert_eq(SaveGameScript.load_best(TMP), 7, "the score should land in the active file")
	assert_true(SaveGameScript.load_setting("seated", TMP), "and so should the setting")
