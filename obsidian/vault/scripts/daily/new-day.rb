#!/usr/bin/env ruby
# Keeps daily_log.md in this outline, newest first:
#
#   # 2026
#   ## [[logs/2026/weekly/w47/w47_TODO|w47]]
#   ### **wednesday, november 18**
#
# Link to a day without the asterisks: [[daily_log#2026#wednesday, november 18]].
#
# Daily mode (no arguments): adds a day heading for today and for each missed
# weekday since the newest day. Saturday and Sunday are not added.
#
# Each run rebuilds the year and week headings from the day headings:
# - Year headings use the calendar year, so a week that crosses New Year
#   shows under both years.
# - A week heading links to its TODO note when the note exists. The current
#   week always links, because new-week.rb creates the note at the same time.
# - Plain date lines ("tuesday, nov 17") become day headings.
# - Other headings with level 1 to 3 become level 4, so they stay inside their day.
#
# Pass --backfill to only rebuild the outline and add no days.

require 'date'

# launchd starts the script without LANG, and then Ruby reads files as US-ASCII.
Encoding.default_external = Encoding::UTF_8

ROOT = File.expand_path('../..', __dir__)
LOG_PATH = ENV.fetch('DAILY_LOG', File.join(ROOT, 'daily_log.md'))
WEEKDAYS = Date::DAYNAMES.map(&:downcase)
MONTHS = Date::MONTHNAMES.compact.map(&:downcase)
DATE_RE = /\A(?:\#{1,3} )?(?:\*\*)?(#{WEEKDAYS.join('|')}), ([a-z]+) (\d{1,2})(?:\*\*)?\s*\z/i
STRUCTURE_RES = [
  /\A# \d{4}\s*\z/,                           # year
  /\A## (?:\[\[[^\]|]*\|)?w\d{2}(?:\]\])?\s*\z/, # week
  /\A# w\d{2}\s*\z/                           # old week format
].freeze
HEADING_RE = /\A(\#{1,3}) (.*)\z/

def day_heading(date)
  "### **#{WEEKDAYS[date.wday]}, #{MONTHS[date.month - 1]} #{date.day}**"
end

def week_heading(date)
  label = format('w%02d', date.cweek)
  rel = "logs/#{date.cwyear}/weekly/#{label}/#{label}_TODO"
  linked = File.exist?(File.join(ROOT, "#{rel}.md")) || same_week?(date, Date.today)
  linked ? "## [[#{rel}|#{label}]]" : "## #{label}"
end

def same_week?(a, b)
  a.cwyear == b.cwyear && a.cweek == b.cweek
end

# The log has no years in day headings. Use the newest year that puts the
# date on or before ref.
def parse_date(line, ref)
  m = DATE_RE.match(line.strip) or return nil
  weekday, month_text, day = m[1].downcase, m[2].downcase, m[3].to_i
  month = MONTHS.index { |name| month_text.length >= 3 && name.start_with?(month_text) }
  abort "Unknown month in line: #{line.inspect}" unless month

  date = Date.new(ref.year, month + 1, day)
  date = date.prev_year if date > ref
  abort "Weekday does not match date in line: #{line.inspect} (#{date})" unless WEEKDAYS[date.wday] == weekday
  date
end

def rebuild(text)
  ref = Date.today
  prev = nil
  out = []
  skip_blank = false
  text.lstrip.each_line(chomp: true) do |line|
    # Drop old year and week headings (and the blank line after them).
    next skip_blank = true if STRUCTURE_RES.any? { |re| line.match?(re) }
    next skip_blank = false if skip_blank && line.strip.empty?

    skip_blank = false
    if (date = parse_date(line, ref))
      new_year = prev.nil? || date.year != prev.year
      out << "# #{date.year}" << '' if new_year
      out << week_heading(date) << '' if new_year || !same_week?(date, prev)
      out << day_heading(date)
      ref = prev = date
    elsif (m = HEADING_RE.match(line))
      out << "#### #{m[2]}"
    else
      out << line
    end
  end
  out.join("\n") + "\n"
end

def newest_day(text)
  ref = Date.today
  text.each_line { |line| (date = parse_date(line, ref)) and return date }
  nil
end

# Shows a macOS notification, so a failed launchd run is not silent.
def notify_failure(error)
  message = error.is_a?(SystemExit) ? 'The script stopped. See the log.' : "#{error.class}: #{error.message}"
  system('osascript', '-e', 'on run argv', '-e',
         'display notification (item 1 of argv) with title (item 2 of argv) subtitle (item 3 of argv)',
         '-e', 'end run', message[0, 200], 'daily_log.md not updated', '~/Library/Logs/kpdx/new-day.log')
end

def main
  text = File.read(LOG_PATH)
  new_days = []

  unless ARGV.include?('--backfill')
    last = newest_day(text) || Date.today - 1
    new_days = ((last + 1)..Date.today).select { |d| (1..5).cover?(d.wday) }
    text = new_days.reverse.map { |d| "#{day_heading(d)}\n\n" }.join + text.lstrip
  end

  result = rebuild(text)
  if result == File.read(LOG_PATH)
    puts 'No change.'
  else
    tmp = "#{LOG_PATH}.tmp"
    File.write(tmp, result)
    File.rename(tmp, LOG_PATH)
    puts new_days.empty? ? "Rebuilt #{LOG_PATH}" : "Added #{new_days.map(&:iso8601).join(', ')} to #{LOG_PATH}"
  end
end

begin
  main
rescue Exception => e # rubocop:disable Lint/RescueException
  notify_failure(e) unless e.is_a?(SystemExit) && e.success?
  raise
end
