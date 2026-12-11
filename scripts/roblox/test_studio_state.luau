-- Runs studio_state.luau against a fake `game` in Lune: `lune run scripts/roblox/test_studio_state.luau`
local fs = require("@lune/fs")
local luau = require("@lune/luau")
local process = require("@lune/process")

local here = (debug.info(1, "s") :: string):gsub("[^/\\]+$", "")
local source = fs.readFile(here .. "studio_state.luau")

local function V2(x, y)
	return { X = x, Y = y }
end
local function V3(x, y, z)
	return { X = x, Y = y, Z = z }
end

local ISA = {
	TextLabel = { "GuiObject" },
	TextButton = { "GuiButton", "GuiObject" },
	Frame = { "GuiObject" },
	ScrollingFrame = { "GuiObject" },
	ScreenGui = { "LayerCollector" },
	Part = { "BasePart" },
}
local methods = {}
methods.__index = function(self, key)
	return methods[key] or rawget(self, "_props")[key]
end
function methods.IsA(self, class)
	if self.ClassName == class then
		return true
	end
	for _, c in ISA[self.ClassName] or {} do
		if c == class then
			return true
		end
	end
	return false
end
function methods.GetChildren(self)
	return self._children
end
function methods.FindFirstChild(self, name)
	for _, c in self._children do
		if c.Name == name then
			return c
		end
	end
	return nil
end
function methods.FindFirstChildOfClass(self, class)
	for _, c in self._children do
		if c.ClassName == class then
			return c
		end
	end
	return nil
end
methods.WaitForChild = methods.FindFirstChild

local function node(class, name, props, children)
	local n =
		setmetatable({ ClassName = class, Name = name, _props = props or {}, _children = children or {} }, methods)
	for _, c in n._children do
		rawget(c, "_props").Parent = n
	end
	return n
end
local function gui(class, name, pos, size, props, children)
	props = props or {}
	props.Visible = if props.Visible == nil then true else props.Visible
	props.AbsolutePosition, props.AbsoluteSize = V2(pos[1], pos[2]), V2(size[1], size[2])
	props.ClipsDescendants = props.ClipsDescendants or false
	props.BackgroundTransparency = props.BackgroundTransparency or 0
	return node(class, name, props, children)
end

local function hud()
	return node("ScreenGui", "HUD", { Enabled = true, AbsolutePosition = V2(0, 0), AbsoluteSize = V2(375, 667) }, {
		gui(
			"TextLabel",
			"Title",
			{ 10, 10 },
			{ 100, 20 },
			{ Text = "שלום עולם, זה טקסט ארוך מדי לתווית", TextFits = false }
		),
		gui("TextButton", "Buy", { 20, 40 }, { 30, 30 }, { Text = "Buy", TextFits = true }),
		gui("Frame", "Panel", { 300, 600 }, { 200, 100 }, { ClipsDescendants = true }, {
			gui("TextLabel", "Inside", { 450, 650 }, { 100, 20 }, { Text = "ok", TextFits = true }),
		}),
		gui("Frame", "Hidden", { 0, 0 }, { 10, 10 }, { Visible = false }, {
			gui("TextLabel", "Never", { 0, 0 }, { 10, 10 }, { Text = "x", TextFits = false }),
		}),
		node("UIListLayout", "Layout"),
	})
end

local Enum = { MessageType = { MessageError = "E", MessageWarning = "W", MessageOutput = "O" } }

local function run(playing, code)
	local screen = hud()
	local playerGui = node("PlayerGui", "PlayerGui", {}, { screen, node("ScreenGui", "Off", { Enabled = false }) })
	local humanoid = node("Humanoid", "Humanoid", {
		Health = 80,
		MaxHealth = 100,
		WalkSpeed = 16,
	})
	function humanoid.GetState()
		return { Name = "Running" }
	end
	local character = node("Model", "Tester", {}, {
		humanoid,
		node("Part", "HumanoidRootPart", { Position = V3(10.4, 3, -5.6) }),
	})
	local player = node("Player", "Tester", { Character = character }, { playerGui })
	local camera = { ViewportSize = V2(375, 667), CFrame = { Position = V3(0, 10, 20) } }
	local sizes = { Phone375 = V2(812, 375), PC1080 = V2(1920, 1080) }
	local simulator = { current = "default", calls = {} }
	function simulator.GetDeviceListAsync()
		return { "Phone375", "PC1080" }
	end
	function simulator.GetDeviceAsync()
		return simulator.current
	end
	function simulator.SetDeviceAsync(_, id)
		table.insert(simulator.calls, "set " .. id)
		simulator.current = id
		camera.ViewportSize = sizes[id]
		rawget(screen, "_props").AbsoluteSize = sizes[id]
	end
	function simulator.StopSimulationAsync()
		table.insert(simulator.calls, "stop")
		simulator.current = "default"
	end
	local services = {
		StudioDeviceSimulatorService = simulator,
		Players = {
			LocalPlayer = if playing then player else nil,
			GetPlayers = function()
				return { player }
			end,
		},
		GuiService = {
			GetGuiInset = function()
				return V2(0, 36), V2(0, 0)
			end,
		},
		LogService = {
			GetLogHistory = function()
				return {
					{ message = "boom", messageType = "E" },
					{ message = "hi", messageType = "O" },
					{ message = "careful", messageType = "W" },
					{ message = "boom", messageType = "E" },
				}
			end,
		},
		RunService = {
			IsRunning = function()
				return playing
			end,
			IsClient = function()
				return playing
			end,
		},
		StarterGui = node("StarterGui", "StarterGui", {}, { hud() }),
	}
	local game = {
		GetService = function(_, name)
			return services[name]
		end,
	}
	local env = setmetatable({
		game = game,
		workspace = { CurrentCamera = camera },
		Enum = Enum,
		task = { wait = function() end },
	}, { __index = _G })
	local chunk = luau.load(code or source, { environment = env, debugName = "studio_state" })
	return chunk(), simulator
end

local failures = 0
local function expect(text, part)
	if not string.find(text, part, 1, true) then
		failures += 1
		print("FAIL: missing " .. part)
	end
end

local client = run(true)
print(client)
expect(client, "client · Tester at 10,3,-6 · health 80/100 · Running · speed 16")
expect(client, "screen 375x667 · top inset 36 · camera at 0,10,20")
expect(client, "ui (PlayerGui): 1 ScreenGuis on · 4 shown · 1 text cut · 1 taps under 44 px · 1 off screen")
expect(client, 'text cut: HUD/Title "שלום עולם, זה טקסט ארוך…" 100x20')
expect(client, "small tap: HUD/Buy 30x30")
expect(client, "off screen: HUD/Panel at 300,600 200x100 (screen 375x667)")
expect(client, "log: 2 errors, 1 warnings")
expect(client, "E boom (x2)")
expect(client, "W careful")

local edit = run(false)
expect(edit, "edit · players 1")
expect(edit, "ui (StarterGui): 1 ScreenGuis on")

local devices = 'devices = { "Phone375", "Nope", "PC1080" } :: { string },'
local withDevices, n = source:gsub("devices = {} :: { string },", function()
	return devices
end)
assert(n == 1, "CONFIG.devices line not found")
local multi, simulator = run(true, withDevices)
print(multi)
expect(multi, "device Phone375: screen 812x375")
expect(multi, "off screen: HUD/Panel at 300,600 200x100 (screen 812x375)")
expect(multi, "device Nope: not found; ids: Phone375, PC1080")
expect(multi, "device PC1080: screen 1920x1080")
expect(table.concat(simulator.calls, ","), "set Phone375,set PC1080,stop")

print(if failures == 0 then "PASS" else string.format("%d FAILED", failures))
process.exit(if failures == 0 then 0 else 1)
