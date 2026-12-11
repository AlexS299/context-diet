--!strict
-- studio_state.luau: one execute_luau call that returns what a Studio check loop keeps asking for.
-- Player and camera, UI problems found from layout (text that doesn't fit, tap targets under 44 px,
-- visible things off screen) and the last warnings and errors from the Output. About 30 lines.
--
-- Run: pass this file's text as `code` to the Roblox Studio MCP's execute_luau.
--   Client datamodel during play: the player's UI as laid out on the current screen or device.
--   Edit datamodel: StarterGui as shown in the editor viewport.
--   Server datamodel: player and log lines only (the server doesn't lay UI out).
-- It changes nothing, except with CONFIG.devices (below). Take a screenshot only when this report
-- can't answer the question.

local CONFIG = {
	minTap = 44, -- px: buttons smaller than this are hard to hit on a phone
	maxIssues = 12, -- UI problem lines
	maxLogs = 8, -- warning and error lines
	-- Device Simulator ids to check one after another, e.g. { "Phone375", "PC1080" } (an unknown id
	-- prints the list). Edit or Client datamodel. It puts the device you had back at the end, but a
	-- resolution or DPI override is lost, and UI a game picks by touch at start doesn't swap mid-play:
	-- for that, set the device in Edit before Play. Each device waits `settle` seconds; keep the whole
	-- call under execute_luau's 10 s limit.
	devices = {} :: { string },
	settle = 0.5,
}

local Players = game:GetService("Players")
local GuiService = game:GetService("GuiService")
local LogService = game:GetService("LogService")
local RunService = game:GetService("RunService")
local StarterGui = game:GetService("StarterGui")

local out: { string } = {}
local function add(line: string)
	table.insert(out, line)
end

local function int(n: number): number
	return math.floor(n + 0.5)
end

local function vec3(v: Vector3): string
	return string.format("%d,%d,%d", int(v.X), int(v.Y), int(v.Z))
end

local function short(s: string, n: number): string
	s = (s:gsub("%s+", " "))
	local length = utf8.len(s)
	if length and length > n then
		return (s:sub(1, (utf8.offset(s, n + 1) or (#s + 1)) - 1):gsub("%s+$", "")) .. "…"
	end
	return s
end

local function section(name: string, fn: () -> ())
	local ok, err = pcall(fn)
	if not ok then
		add(name .. ": failed (" .. short(tostring(err), 100) .. ")")
	end
end

local mode = if not RunService:IsRunning() then "edit" elseif RunService:IsClient() then "client" else "server"

section("player", function()
	local player = Players.LocalPlayer
	if not player then
		add(string.format("%s · players %d", mode, #Players:GetPlayers()))
		return
	end
	local character = player.Character
	local humanoid = character and character:FindFirstChildOfClass("Humanoid")
	local root = character and character:FindFirstChild("HumanoidRootPart")
	if humanoid and root and root:IsA("BasePart") then
		add(
			string.format(
				"%s · %s at %s · health %d/%d · %s · speed %d",
				mode,
				player.Name,
				vec3(root.Position),
				int(humanoid.Health),
				int(humanoid.MaxHealth),
				humanoid:GetState().Name,
				int(humanoid.WalkSpeed)
			)
		)
	else
		add(string.format("%s · %s · no character", mode, player.Name))
	end
end)

section("camera", function()
	local camera = workspace.CurrentCamera
	if not camera then
		return
	end
	local top = GuiService:GetGuiInset()
	add(
		string.format(
			"screen %dx%d · top inset %d · camera at %s",
			int(camera.ViewportSize.X),
			int(camera.ViewportSize.Y),
			int(top.Y),
			vec3(camera.CFrame.Position)
		)
	)
end)

local function uiReport(cap: number)
	local player = Players.LocalPlayer
	local root: Instance = if player then player:WaitForChild("PlayerGui", 2) or StarterGui else StarterGui
	local issues: { string } = {}
	local counts: { [string]: number } = { guis = 0, shown = 0, text = 0, tap = 0, off = 0 }

	local function path(inst: Instance, gui: Instance): string
		local parts: { string } = {}
		local node: Instance? = inst
		while node and node ~= gui and #parts < 3 do
			table.insert(parts, 1, node.Name)
			node = node.Parent
		end
		return gui.Name .. "/" .. table.concat(parts, "/")
	end

	local function note(kind: string, line: string)
		counts[kind] += 1
		if #issues < cap then
			table.insert(issues, line)
		end
	end

	local function check(g: GuiObject, gui: ScreenGui, clipped: boolean)
		counts.shown += 1
		local pos, size = g.AbsolutePosition, g.AbsoluteSize
		local where = string.format("%dx%d", int(size.X), int(size.Y))
		if (g:IsA("TextLabel") or g:IsA("TextButton") or g:IsA("TextBox")) and g.Text ~= "" and not g.TextFits then
			note("text", string.format('text cut: %s "%s" %s', path(g, gui), short(g.Text, 24), where))
		end
		if g:IsA("GuiButton") and (size.X < CONFIG.minTap or size.Y < CONFIG.minTap) then
			note("tap", string.format("small tap: %s %s", path(g, gui), where))
		end
		local area, origin = gui.AbsoluteSize, gui.AbsolutePosition
		local draws = not (g:IsA("Frame") and g.BackgroundTransparency >= 1)
		if not clipped and draws and size.X > 0 and size.Y > 0 then
			local left, topEdge = pos.X - origin.X, pos.Y - origin.Y
			if left < -1 or topEdge < -1 or left + size.X > area.X + 1 or topEdge + size.Y > area.Y + 1 then
				note(
					"off",
					string.format(
						"off screen: %s at %d,%d %s (screen %dx%d)",
						path(g, gui),
						int(left),
						int(topEdge),
						where,
						int(area.X),
						int(area.Y)
					)
				)
			end
		end
	end

	local function walk(node: Instance, gui: ScreenGui, clipped: boolean)
		for _, child in node:GetChildren() do
			if child:IsA("GuiObject") then
				if child.Visible then
					check(child, gui, clipped)
					walk(child, gui, clipped or child.ClipsDescendants or child:IsA("ScrollingFrame"))
				end
			elseif not child:IsA("LayerCollector") then
				walk(child, gui, clipped) -- layouts, constraints, folders
			end
		end
	end

	for _, gui in root:GetChildren() do
		if gui:IsA("ScreenGui") and gui.Enabled then
			counts.guis += 1
			walk(gui, gui, false)
		end
	end
	add(
		string.format(
			"ui (%s): %d ScreenGuis on · %d shown · %d text cut · %d taps under %d px · %d off screen",
			root.Name,
			counts.guis,
			counts.shown,
			counts.text,
			counts.tap,
			CONFIG.minTap,
			counts.off
		)
	)
	for _, line in issues do
		add("  " .. line)
	end
end

local function deviceReports()
	local simulator = game:GetService("StudioDeviceSimulatorService")
	local known: { [string]: boolean } = {}
	local list = simulator:GetDeviceListAsync()
	for _, id in list do
		known[id] = true
	end
	local before = simulator:GetDeviceAsync()
	local cap = math.max(4, CONFIG.maxIssues // #CONFIG.devices)
	local ok, err = pcall(function()
		for _, id in CONFIG.devices do
			if not known[id] then
				add(string.format("device %s: not found; ids: %s", id, short(table.concat(list, ", "), 300)))
				continue
			end
			simulator:SetDeviceAsync(id)
			task.wait(CONFIG.settle) -- let the layout follow the new screen
			local camera = workspace.CurrentCamera
			local size = if camera then camera.ViewportSize else Vector2.zero
			add(string.format("device %s: screen %dx%d", id, int(size.X), int(size.Y)))
			section("ui", function()
				uiReport(cap)
			end)
		end
	end)
	if before == "default" then
		simulator:StopSimulationAsync()
	else
		simulator:SetDeviceAsync(before)
	end
	if not ok then
		error(err, 0)
	end
end

section("ui", function()
	if mode == "server" then
		add("ui: run this in the Client datamodel to check layout")
	elseif #CONFIG.devices > 0 then
		deviceReports()
	else
		uiReport(CONFIG.maxIssues)
	end
end)

section("log", function()
	local errors, warnings = 0, 0
	local seen: { [string]: number } = {}
	local order: { string } = {}
	for _, entry in LogService:GetLogHistory() do
		local kind = entry.messageType
		if kind == Enum.MessageType.MessageError or kind == Enum.MessageType.MessageWarning then
			if kind == Enum.MessageType.MessageError then
				errors += 1
			else
				warnings += 1
			end
			local key = (if kind == Enum.MessageType.MessageError then "E " else "W ") .. short(entry.message, 140)
			if not seen[key] then
				table.insert(order, key)
			end
			seen[key] = (seen[key] or 0) + 1
		end
	end
	add(string.format("log: %d errors, %d warnings in the last 512 Output lines", errors, warnings))
	for i = math.max(1, #order - CONFIG.maxLogs + 1), #order do
		local key = order[i]
		add("  " .. key .. (if seen[key] > 1 then string.format(" (x%d)", seen[key]) else ""))
	end
end)

return table.concat(out, "\n")
