-- Dark frames: `count` captures with the camera's dark-frame flag on, for
-- building a noise map on the PC. Cover the lens first. The flag is put back
-- to what it was afterwards.
--
-- rfi.capture.darkframe(bool) sets the same flag as the console's
-- `rfidarkframe` ("Enable dark frame"); what the firmware does differently
-- with it set is still to be confirmed on hardware (compare the .TXT/.RAW of
-- a frame taken with and without it).

local C = xly.config({
  count = 3,          -- 1..20
  delay = 5,          -- seconds to cover the lens before the first frame
  log = "i:/lua/darkframes.log",
})

assert(C.count >= 1 and C.count <= 20, "count must be 1..20")
assert(C.delay >= 0, "delay must be >= 0")
xly.LOG_PATH = C.log ~= "" and C.log or nil

local before = nil

xly.run("darkframes", function()
  before = xly.flag("darkframe")
  xly.log("dark-frame flag was %s; cover the lens (%ds)", tostring(before), C.delay)
  xly.sleep(C.delay)
  xly.flag("darkframe", true)
  for i = 1, C.count do
    local ok = xly.capture()
    xly.log("dark frame %d/%d %s", i, C.count, ok and "" or "(timed out)")
  end
end, function()
  if before ~= nil then
    xly.flag("darkframe", before)
    xly.log("dark-frame flag restored to %s", tostring(before))
  end
end)
