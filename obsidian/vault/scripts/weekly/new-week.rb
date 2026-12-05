#!/usr/bin/env ruby
# Creates the weekly folder logs/<YYYY>/weekly/w<WW>/ for the current ISO week:
#   - w<WW>_TODO.md      (focus task list; used by scripts/weekly/todo-site/build.rb)
#   - w<WW>_notes.md     (loose brain dump board)
#   - w<WW>_created.base (Obsidian Bases view of notes created during the week)
#
# Pass --next to create files for next week, or pass YYYY-WNN / YYYY-MM-DD for a specific week.

require 'date'
require 'fileutils'

def week_start(date = Date.today)
  days_since_monday = (date.wday - 1) % 7
  date - days_since_monday
end

arg = ARGV.find { |a| !a.start_with?('--') }
monday =
  if arg && arg =~ /\A(\d{4})-W(\d{1,2})\z/i
    Date.commercial(Regexp.last_match(1).to_i, Regexp.last_match(2).to_i, 1)
  elsif arg
    week_start(Date.parse(arg))
  else
    week_start
  end
monday += 7 if ARGV.include?('--next')
next_monday = monday + 7

week_num = format('w%02d', monday.cweek)
weekly_root_rel = "logs/#{monday.cwyear}/weekly"
week_dir = File.expand_path("../../#{weekly_root_rel}/#{week_num}", __dir__)
FileUtils.mkdir_p(week_dir)

todo_path = File.join(week_dir, "#{week_num}_TODO.md")
notes_path = File.join(week_dir, "#{week_num}_notes.md")
created_path = File.join(week_dir, "#{week_num}_created.base")

start_str = monday.strftime('%Y-%m-%d')
end_str = next_monday.strftime('%Y-%m-%d')

files = {
  todo_path => "",
  notes_path => <<~MD,
    ---
    created: #{start_str}
    ---

    [[#{week_num}_TODO]] · [[#{week_num}_created.base]]

  MD
  created_path => <<~YAML
    views:
      - type: list
        name: Created in #{week_num}
        filters:
          and:
            - file.ext == "md"
            - not:
                - file.folder.startsWith("#{weekly_root_rel}")
                - file.folder.startsWith("templates")
            - or:
                - and:
                    - created
                    - date(created) >= date("#{start_str}")
                    - date(created) < date("#{end_str}")
                - and:
                    - not:
                        - created
                    - file.ctime >= date("#{start_str}")
                    - file.ctime < date("#{end_str}")
        groupBy:
          property: file.folder
          direction: ASC
        order:
          - file.name
        sort:
          - property: file.ctime
            direction: DESC
        markers: bullet
        indentProperties: true
  YAML
}

created = []
files.each do |path, content|
  if File.exist?(path)
    puts "Already exists, skipped: #{path}"
  else
    File.write(path, content)
    created << path
    puts "Created #{path}"
  end
end

puts "Nothing new to create for #{week_num}." if created.empty?
