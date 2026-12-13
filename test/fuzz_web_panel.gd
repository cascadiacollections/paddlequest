extends PaddleFuzz

## The web panel's allowlist and its ray-to-page arithmetic.
##
## The allowlist is the one part of this project that is a security boundary:
## it decides what a WebView inside the app is allowed to load, and it does so
## by taking a URL apart by hand. test_jukebox.gd pins the tricks somebody
## thought of. This builds URLs out of the pieces those tricks are made from -
## userinfo that looks like a host, a second scheme in the path, a port that is
## not a number, a backslash - in far more arrangements than anyone would type.

## Hosts an allowlist might carry, and what gets built around them.
const LISTED: Array[String] = [
	"youtube.com", "spotify.com", "soundcloud.com", "bandcamp.com", "a.b.example", "localhost"
]
const STRANGERS: Array[String] = [
	"evil.example", "example.org", "com", "youtube.co", "outube.com", "127.0.0.1", "xn--80ak6aa92e"
]
const SCHEMES: Array[String] = [
	"https://",
	"https://",
	"https://",
	"https://",
	"HTTPS://",
	"hTtPs://",
	"http://",
	"file://",
	"content://",
	"intent://",
	"ftp://",
	"javascript:",
	"data:",
	"https:/",
	"https:",
	"",
]
## What can follow the authority, each ending it in its own way.
const TAIL_STARTS: Array[String] = ["/", "/", "\\", "?", "#"]
## Pieces of a path, a query or userinfo. None of them contains a character
## that ends the authority, so wherever they go, the host is where it was.
const FILLER: Array[String] = [
	"a", "watch", "v=1", "%2F", "%40", "%5C", ".", "..", "-", "_", "~", "&", "=", "+", ";", ","
]
## Extra pieces only a path or a query can hold.
const TAIL_ONLY: Array[String] = ["/", "\\", "?", "#", "@", ":", "://", "https://", "[", "]", "//"]
## And the ones userinfo can: an @ of its own, since the host follows the last.
const USERINFO_ONLY: Array[String] = [":", "@", "[", "]"]
const PADDING: Array[String] = ["", "", "", " ", "  ", "\t", "\n", " \t\n"]
## Anything, in any order. The pieces above plus the ones that only make
## sense as an attack.
const SOUP: Array[String] = [
	"https://",
	"https://",
	"HTTPS://",
	"http://",
	"https:/",
	"://",
	"//",
	"/",
	"\\",
	"?",
	"#",
	"@",
	"@",
	":",
	":",
	"[",
	"]",
	".",
	".",
	"..",
	" ",
	"\t",
	"\n",
	"%2F",
	"%40",
	"%5C",
	"%23",
	"%",
	"443",
	"x",
	"-",
	"music.",
	"not",
	"youtube.com",
	"youtube.com",
	"YouTube.COM",
	"evil.example",
	"::1",
	"。",
	"．",
	"／",
	"＠",
	"­",
	"​",
]

var _script_shape := RegEx.create_from_string(
	"^window\\.xrCursor&&xrCursor\\((-1,-1|([01]\\.[0-9]{4}),([01]\\.[0-9]{4}))\\)$"
)
var _status_shape := RegEx.create_from_string(
	"^show=(true|false) embed=false at=(hidden|[01]\\.[0-9]{2},[01]\\.[0-9]{2})$"
)


func _mixed_case(rng: RandomNumberGenerator, text: String) -> String:
	match rng.randi() % 4:
		0:
			return text.to_upper()
		1:
			var out := ""
			for i in text.length():
				out += text[i].to_upper() if rng.randf() < 0.5 else text[i]
			return out
	return text


func _filler(rng: RandomNumberGenerator, from: Array, most: int) -> String:
	var out := ""
	for i in rng.randi_range(0, most):
		# A listed host as often as not: the whole point of the userinfo and
		# query tricks is to get an allowed name into the URL somewhere.
		out += pick(rng, LISTED) if rng.randf() < 0.3 else pick(rng, from)
	return out


## An allowlist as somebody might type one into the inspector: padded, in
## capitals, with a blank row left in, or with nothing in it at all.
func _hosts(rng: RandomNumberGenerator) -> PackedStringArray:
	var hosts := PackedStringArray()
	for i in rng.randi_range(0, 4):
		var entry: String = pick(rng, LISTED)
		if rng.randf() < 0.1:
			entry = pick(rng, ["", " ", "."])
		hosts.append(pick(rng, PADDING) + _mixed_case(rng, entry) + pick(rng, PADDING))
	return hosts


## A host that is on the list, under it, nearly on it, or nowhere near it.
func _host(rng: RandomNumberGenerator, hosts: PackedStringArray) -> String:
	var listed: String = pick(rng, LISTED)
	if not hosts.is_empty() and rng.randf() < 0.7:
		listed = hosts[rng.randi() % hosts.size()].strip_edges().to_lower()
	var kinds: Array[String] = [
		listed,
		listed,
		pick(rng, ["music.", "www.", "a.b.", "-.", "x--y."]) + listed,
		pick(rng, ["music.", "www.", "a.b.", "-.", "x--y."]) + listed,
		"not" + listed,
		listed + "." + pick(rng, STRANGERS),
		listed + pick(rng, [".", "x", "-", ".co"]),
		pick(rng, ["[::1]", "[2001:db8::1]", "[::ffff:1.2.3.4]"]),
		pick(rng, STRANGERS),
		pick(rng, STRANGERS),
	]
	return pick(rng, kinds)


## The allowlist rule, worked out on labels and not on strings: the host's
## last labels are an entry's labels.
func _on_the_list(host: String, hosts: PackedStringArray) -> bool:
	var labels := host.split(".")
	for entry in hosts:
		var wanted := entry.strip_edges().to_lower()
		if wanted.is_empty():
			continue
		var want := wanted.split(".")
		if want.size() <= labels.size() and labels.slice(labels.size() - want.size()) == want:
			return true
	return false


## A URL assembled from known parts, so what its host is and whether it may
## load are known without asking the code that is being tested.
func test_a_url_built_from_parts_gives_back_its_host() -> void:
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(6000):
			var rng := case_rng("url_parts", fuzz_seed, case)
			var hosts := _hosts(rng)
			var scheme: String = pick(rng, SCHEMES)
			var host := _mixed_case(rng, _host(rng, hosts))
			var url := scheme
			if rng.randf() < 0.3:
				url += _filler(rng, FILLER + USERINFO_ONLY, 3) + "@"
			url += host
			if rng.randf() < 0.3:
				url += ":" + pick(rng, ["", "443", "8443", "0", "65536", "x", "443x"])
			if rng.randf() < 0.6:
				url += pick(rng, TAIL_STARTS) + _filler(rng, FILLER + TAIL_ONLY, 5)
			url = pick(rng, PADDING) + url + pick(rng, PADDING)

			var problem := ""
			var is_https := scheme.to_lower() == "https://"
			var may_load := is_https and _on_the_list(host.to_lower(), hosts)
			if scheme.ends_with("://") and XRWebPanel.host_of(url) != host.to_lower():
				problem = "host_of gave '%s', built with '%s'" % [XRWebPanel.host_of(url), host]
			elif XRWebPanel.is_allowed(url, hosts) != may_load:
				problem = "is_allowed gave %s for host '%s'" % [not may_load, host]
			elif XRWebPanel.is_allowed(url, PackedStringArray()):
				problem = "an empty allowlist let it through"
			if problem != "":
				flunk(
					"url_parts", fuzz_seed, case, "%s; hosts %s; url %s" % [problem, hosts, [url]]
				)
			if flunked_enough():
				break
	assert_no_flunks("url_parts")


## The host a browser would connect to for an https URL, read off one
## character at a time: the authority runs to the first of / \ ? #, userinfo
## ends at its last @, and a port starts at the last colon outside brackets.
func _scanned_host(url: String) -> String:
	var text := url.strip_edges().to_lower()
	if not text.begins_with("https://"):
		return ""
	var host := ""
	for i in range(8, text.length()):
		var c := text[i]
		if c in "/\\?#":
			break
		host = "" if c == "@" else host + c
	if host.begins_with("["):
		return host.get_slice("]", 0) + "]" if host.contains("]") else ""
	return host.left(host.rfind(":")) if host.contains(":") else host


## No structure at all: URL-shaped pieces in any order. Nothing gets through
## unless a second, differently written reading of the same string agrees
## that its host is on the list.
func test_no_arrangement_of_url_pieces_gets_past_the_allowlist() -> void:
	var let_through := 0
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(6000):
			var rng := case_rng("url_soup", fuzz_seed, case)
			var hosts := PackedStringArray(["youtube.com"])
			if rng.randf() < 0.3:
				hosts = _hosts(rng)
			var url := "https://" if rng.randf() < 0.8 else ""
			for piece in rng.randi_range(1, 9):
				url += pick(rng, SOUP)

			var allowed := XRWebPanel.is_allowed(url, hosts)
			var host := _scanned_host(url)
			var may_load := not host.is_empty() and _on_the_list(host, hosts)
			let_through += int(allowed)
			if allowed != may_load:
				flunk(
					"url_soup",
					fuzz_seed,
					case,
					(
						"is_allowed gave %s, host reads as '%s'; hosts %s; url %s"
						% [allowed, host, hosts, [url]]
					)
				)
			if flunked_enough():
				break
	assert_no_flunks("url_soup")
	# A generator that never made an allowed URL would pass this by saying no
	# to everything.
	if OS.get_environment("FUZZ_ONLY").is_empty():
		assert_gt(let_through, 0, "none of the soup was a URL that may load")


## Where the ray is, to where the page is touched and where its cursor is
## drawn. Each step is one line, and the ways it goes wrong are quiet: a press
## a few pixels off, or a script the page cannot parse.
func test_any_ray_hit_maps_to_one_point_on_the_page() -> void:
	var panel := XRWebPanel.new()
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(6000):
			var rng := case_rng("panel_point", fuzz_seed, case)
			var problem := _point_problem(rng, panel)
			if problem != "":
				flunk("panel_point", fuzz_seed, case, problem)
			if flunked_enough():
				break
	panel.free()
	assert_no_flunks("panel_point")


func _point_problem(rng: RandomNumberGenerator, panel: XRWebPanel) -> String:
	var quad := Vector2(rng.randf_range(0.05, 6.0), rng.randf_range(0.05, 6.0))
	panel.quad_size = quad
	var hit := Vector3(
		hostile_float(rng, -quad.x, quad.x), hostile_float(rng, -quad.y, quad.y), 0.0
	)
	var uv := panel.local_to_uv(hit)
	var on := XRWebPanel.uv_is_on_panel(uv)

	# On the panel exactly when inside the quad. A hair either side of the
	# edge is allowed to round either way.
	var inside := absf(hit.x) <= quad.x / 2.0 and absf(hit.y) <= quad.y / 2.0
	var edge := minf(absf(absf(hit.x) - quad.x / 2.0), absf(absf(hit.y) - quad.y / 2.0))
	if on != inside and edge > 1e-5:
		return "hit %s on a %s quad: uv %s, on panel %s" % [hit, quad, uv, on]

	# Page coordinates run right and down from the top left, so a hit right
	# of the quad's centre is past half way across and one above it is not
	# yet half way down. Backwards, every press lands in the mirror image.
	var right_way := signf(uv.x - 0.5) == signf(hit.x) and signf(0.5 - uv.y) == signf(hit.y)
	if is_finite_vec3(hit) and absf(hit.x) > 1e-6 and absf(hit.y) > 1e-6 and not right_way:
		return "hit %s on a %s quad came out at uv %s" % [hit, quad, uv]

	var problem := _page_problem(rng, uv, on)
	return problem if problem != "" else _off_device_problem(rng, panel, uv, on)


## The touch and the cursor for one uv, on a surface of any size and density.
func _page_problem(rng: RandomNumberGenerator, uv: Vector2, on: bool) -> String:
	var surface := Vector2i(rng.randi_range(1, 4096), rng.randi_range(1, 4096))
	var ratio: float = pick(rng, [1.0, 1.5, 2.0, 3.0])
	var px := XRWebPanel.uv_to_surface_px(uv, surface)
	var css := XRWebPanel.cursor_css_center(uv, Vector2(surface) / ratio)
	var script := XRWebPanel.cursor_script(uv)
	var shape := _script_shape.search(script)
	if shape == null:
		return "cursor_script(%s) is '%s'" % [uv, script]
	if not on:
		var hidden := css == XRWebPanel.CURSOR_HIDDEN and shape.get_string(1) == "-1,-1"
		return "" if hidden else "off the panel at %s but the cursor shows: %s" % [uv, script]

	if px.x < 0.0 or px.y < 0.0 or px.x > surface.x or px.y > surface.y:
		return "uv %s lands at pixel %s, off a %s surface" % [uv, px, surface]
	if not (css * ratio).is_equal_approx(px):
		return "cursor centre %s x%.1f is not the touch at %s" % [css, ratio, px]
	# Four decimal places: half of the last one, and a little for the float.
	var sent := Vector2(float(shape.get_string(2)), float(shape.get_string(3)))
	if absf(sent.x - uv.x) > 0.000051 or absf(sent.y - uv.y) > 0.000051:
		return "the page was told %s for uv %s" % [sent, uv]
	return ""


## Off-device there is no WebView: asking must be safe and must say no.
func _off_device_problem(
	rng: RandomNumberGenerator, panel: XRWebPanel, uv: Vector2, on: bool
) -> String:
	panel.show_cursor = rng.randf() < 0.8
	var touched := panel.send_touch(rng.randi_range(-2, 5), uv)
	if touched or panel.tap(uv) or panel.point_at(uv):
		return "a touch or a cursor move at %s claimed to reach a page" % uv
	var wanted: Vector2 = panel.get("_cursor_wanted")
	if wanted != (uv if on and panel.show_cursor else XRWebPanel.CURSOR_HIDDEN):
		return "pointing at %s (show_cursor %s) asks for %s" % [uv, panel.show_cursor, wanted]
	if _status_shape.search(panel.cursor_status()) == null:
		return "cursor_status() is '%s'" % panel.cursor_status()
	return ""
