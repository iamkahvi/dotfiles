-- Rex configuration (managed in ~/dotfiles/rex/init.lua)
-- Trust pi OSC 7577 Program Resume reports (`pi --session <uuid>`).
rex.set("resume.trust.pi", {
  command = { "pi", "--session", rex.match.uuid },
})

rex.action{
  name        = "pi_search",
  title       = "Search Open Pi Sessions…",
  description = "Search text across all open pi sessions and jump to the matching pane.",
  category    = "Pi",
  keywords    = "pi recall search sessions find transcript",
  args        = { query = "string?" },
  run         = function(ctx, args)
    local script = os.getenv("HOME") .. "/.config/rex/pi-search.py"
    local cmd = { "/usr/bin/python3", script }
    if ctx.client_id then
      table.insert(cmd, "--client")
      table.insert(cmd, ctx.client_id)
    end
    if args.query and args.query ~= "" then
      table.insert(cmd, "--query")
      table.insert(cmd, args.query)
    end
    local res, err = rex.session.new_layer{
      bounds = { 0.06, 0.06, 0.88, 0.88 },
      focus  = true,
      layout = rex.layout.block{
        flavor  = "com.superlogical.terminal.shell",
        label   = "Search Pi Sessions",
        options = {
          command = cmd,
          shell   = "none",
        },
      },
    }
    if err ~= nil then error(err, 0) end
    return res
  end,
}

rex.bind("shift+cmd+f", "pi_search")
