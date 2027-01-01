# Check one Ruby source file without running it. Started as a separate process, because it loads libraries.
#
# Usage: source_check.rb FILE [rails]
# Prints what is wrong and exits with 1, or prints nothing and exits with 0. Exits with 75 when it cannot check.
#
# Loads only well-known parts of Ruby's own library that the file requires, and Rails when asked for.
# When a name could come from somewhere this cannot see, nothing is said about it.
require 'ripper'
require 'set'
require 'did_you_mean'

module PoiCheck
  LIBRARY = %w[English base64 benchmark bigdecimal bigdecimal/util cgi coverage csv date delegate digest digest/md5 digest/sha1 digest/sha2 erb etc fiddle fileutils find
               forwardable io/console io/wait ipaddr json logger matrix monitor net/http net/https objspace observer open-uri open3 openssl optparse ostruct pathname pp prime
               psych pstore rational securerandom set shellwords singleton socket stringio strscan tempfile time timeout tmpdir tsort uri weakref yaml zlib].to_set.freeze
  PARENTS = { 'ApplicationRecord' => 'ActiveRecord::Base', 'ApplicationController' => 'ActionController::Base', 'ApplicationJob' => 'ActiveJob::Base',
              'ApplicationMailer' => 'ActionMailer::Base' }.freeze
  RAILS_CODE = /^\s*(?:class\s+\S+\s*<\s*(?:Application(?:Record|Controller|Job|Mailer)|Active(?:Record|Job)::|Action(?:Controller|Mailer)::)|Rails\.application\.)/
  QUEUE = %w[limits_concurrency].freeze  # added by Solid Queue, which new Rails apps have
  PARTS = %i[class module def defs assign void_stmt].freeze  # statements that start nothing
  CALLS = %i[call command command_call fcall vcall].freeze
  LITERALS = { string_literal: String, array: Array, hash: Hash, symbol_literal: Symbol, regexp_literal: Regexp, :@int => Integer, :@float => Float, dot2: Range }.freeze

  class Source
    def initialize(source, rails)
      @source, @rails, @problems = source, rails, []
      @defined = Set.new  # names of classes, modules and constants the file makes
      @named = Set.new    # method names the file defines or mentions as a symbol
      @parents = []       # classes and modules this file builds on
      @open = false       # names may come from places this cannot see
    end

    def problems
      tree = Ripper.sexp(@source)
      return [syntax] if tree.nil?
      if !@rails && (found = @source.match(RAILS_CODE)) && !@source.match?(/^\s*require\s+["'](?:rails|action_|active_|bundler)/)
        return ["line #{found.pre_match.count("\n") + 1}: this is Rails code, so check it as rails, e.g. --language rails"]
      end
      collect(tree)
      # A file that only defines things is one part of something: the objects it is given are made elsewhere.
      @part = tree[1].all? { |item| PARTS.include?(item.first) || %w[require require_relative].include?(call_of(item)&.dig(0, 1)) }
      @names = method_names unless @open || @part
      walk(tree)
      @problems.uniq.sort_by(&:first).map { |line, text| "line #{line}: #{text}" }
    end

    private

    def syntax
      RubyVM::InstructionSequence.compile(@source, 'program.rb', 'program.rb')
      'this is not valid Ruby'
    rescue SyntaxError => error
      error.message
    end

    def report(line, text) = @problems << [line, text]

    def node?(item) = item.is_a?(Array) && item.first.is_a?(Symbol)

    def each_child(node, &block) = node.each { |item| block.call(item) if item.is_a?(Array) }

    # First pass: what the file defines and requires.
    def collect(node)
      case node.first
      when :class, :module
        name = constant_name(node[1])
        @defined << name.split('::').last if name
        @parents << resolve(node[2]) if node.first == :class && node[2]
      when :assign, :opassign
        @defined << node[1][-1][1] if node?(node[1]) && node[1][-1].is_a?(Array) && node[1][-1].first == :@const
      when :def, :defs
        name = node[node.first == :def ? 1 : 3][1]
        @named << name
        @open = true if %w[method_missing const_missing].include?(name)  # it answers to any name
      when :@label then @named << node[1].chomp(':')
      when :symbol, :dyna_symbol, :@tstring_content
        text = node.first == :symbol ? node[1][1] : node[1]
        @named << text if text.is_a?(String) && text.length < 80
      when :command, :method_add_arg, :vcall
        called, arguments, receiver = call_of(node)
        needed(called, arguments) if called && receiver.nil?
      when :var_ref then @open = true if node[1].first == :@const && node[1][1] == 'OpenStruct'
      when :sclass then @open = true unless node[1] == [:var_ref, [:@kw, 'self', node[1].dig(1, 2)]]
      end
      each_child(node) { |child| collect(child) }
    end

    def needed(called, arguments)
      case called[1]
      when 'require'
        return @open = true unless (wanted = text_of(arguments.first))
        if LIBRARY.include?(wanted)
          begin
            require wanted
          rescue LoadError
            missing(called, wanted)
          end
        elsif !(@rails && $LOADED_FEATURES.any? { |path| path.end_with?("/#{wanted}.rb") }) && !$LOADED_FEATURES.include?("#{wanted}.so")  # built in
          @open = true unless @rails
          missing(called, wanted) unless $LOAD_PATH.resolve_feature_path(wanted) || Gem::Specification.find_by_path(wanted)
        end
      when 'require_relative', 'load', 'autoload', 'eval', 'instance_eval', 'class_eval', 'const_missing', 'method_missing', 'refine', 'using' then @open = true
      when 'include', 'extend', 'prepend' then arguments.each { |item| (found = resolve(item)) ? @parents << found : @unknown_mixin = true }
      end
    end

    def missing(called, name)
      report(called[2][0], "no library named '#{name}' is installed here. Check that it really exists before you install it, or use Ruby's own library") unless @source.match?(/LoadError|RUBY_(?:ENGINE|PLATFORM|VERSION)/)
    end

    # Second pass: compare every use with what exists.
    def walk(node)
      case node.first
      when :class then return inside_class(node)
      when :const_path_ref then constant(node)
      when :var_ref then constant(node) if node[1].first == :@const
      when :method_add_block
        called, = call_of(node[1])
        block_methods(called, node[2]) if called && @rails
      end
      if %i[command command_call method_add_arg call vcall fcall].include?(node.first)
        called, arguments, receiver = call_of(node)
        call(called, arguments, receiver) if called
        # The call inside method_add_arg has been looked at with its arguments.
        if node.first == :method_add_arg && CALLS.include?(node[1].first)
          each_child(node[1]) { |child| walk(child) }
          return each_child(node[2]) { |child| walk(child) } if node[2]
          return
        end
      end
      each_child(node) { |child| walk(child) }
    end

    # Return [name token, arguments, receiver] of a call, or nil.
    def call_of(node)
      return unless node?(node)
      name, arguments, receiver =
        case node.first
        when :method_add_arg
          inner, _, receiver = call_of(node[1])
          [inner, arguments_of(node[2]), receiver]
        when :command then [node[1], arguments_of(node[2]), nil]
        when :command_call then [node[3], arguments_of(node[4]), node[1]]
        when :call then [node[3], [], node[1]]
        when :fcall, :vcall then [node[1], [], nil]
        end
      [name, arguments, receiver] if name.is_a?(Array) && %i[@ident @const].include?(name.first)
    end

    # A list of argument nodes; holds nil when their number is not certain.
    def arguments_of(node)
      node = node[1] if node?(node) && node.first == :arg_paren
      return [] if node.nil?
      return [nil] unless node?(node) && node.first == :args_add_block
      node[1].first.is_a?(Symbol) ? [nil] : node[1]
    end

    def call(called, arguments, receiver)
      name, line = called[1], called[2][0]
      if receiver.nil?
        unknown_name(name, line) if @names && !@names.include?(name)
      elsif (owner = resolve(receiver))
        return if own?(receiver) || @open && !@rails
        return wrong_method(owner, name, line) unless owner.respond_to?(name)
        made = name == 'new' && owner.is_a?(Class) && owner.method(:new).owner == Class
        count(made ? owner.instance_method(:initialize) : owner.method(name), "#{owner}.#{name}", arguments, line)
      elsif node?(receiver) && (kind = LITERALS[receiver.first]) && !@defined.include?(kind.name) && (!@open || @rails)
        wrong_method(kind, name, line, kind.instance_methods) unless kind.method_defined?(name) || @named.include?(name)
      elsif @names && !@names.include?(name)
        report(line, "no class has a method named '#{name}'#{instead(name, @names)}")
      end
    end

    def unknown_name(name, line)
      report(line, "'#{name}' is not defined#{instead(name, @names)}")
    end

    def wrong_method(owner, name, line, names = owner.respond_to?(:public_methods) ? owner.public_methods : [])
      foreign = owner.is_a?(Module) && owner.respond_to?(:method_missing, true) && owner.method(:method_missing).owner != BasicObject
      return if foreign && !@rails || @named.include?(name)
      report(line, "#{owner} has no method '#{name}'#{instead(name, names)}")
    end

    # Compare the number of arguments with what the method takes.
    def count(method, title, arguments, line)
      return if arguments.any?(&:nil?)
      kinds = method.parameters.map(&:first)
      return if kinds.empty? && method.arity != 0
      keywords = kinds.any? { |kind| %i[key keyreq keyrest].include?(kind) }
      given = arguments.count { |item| !(node?(item) && item.first == :bare_assoc_hash && keywords) }
      least = kinds.count(:req)
      most = kinds.include?(:rest) ? nil : least + kinds.count(:opt)
      return if given >= least && (most.nil? || given <= most)
      report(line, "#{title} takes #{most.nil? ? "at least #{least}" : least == most ? least : "#{least} to #{most}"} positional argument#{most == 1 || most.nil? && least == 1 ? '' : 's'}, not #{given}#{signature(method)}")
    end

    def signature(method)
      return '' if method.parameters.any? { |_, name| name.nil? }  # written in C, so without names
      ': ' + method.parameters.map { |kind, name| { req: name, opt: "#{name} = ...", rest: "*#{name}", keyreq: "#{name}:", key: "#{name}: ...", keyrest: "**#{name}", block: "&#{name}" }[kind].to_s }.join(', ')
    end

    def constant(node)
      return if resolve(node) || own?(node)
      names = constant_name(node)&.split('::') or return
      return if exists?(names) || names.first == 'Gem'  # RubyGems loads itself piece by piece
      if names.length > 1 && (owner = resolve(node[1]))
        report(node[2][2][0], "#{owner} has no constant '#{names.last}'#{instead(names.last, owner.constants)}") if owner.is_a?(Module)
      elsif names.length == 1 && !@rails && !@open && !@part && !@unknown_mixin && @parents.compact.none? { |parent| parent.const_defined?(names.first) }
        report(node[1][2][0], "'#{names.first}' is not defined; define it, or require its library#{instead(names.first, Object.constants)}")
      end
    end

    # Statements directly in the body of a class that is built on a Rails class.
    def inside_class(node)
      parent = node[2] && node[2].first == :aref ? node[2][1] : node[2]
      base = @rails && parent && (resolve(parent) || named(PARENTS[constant_name(parent)]))
      walk(node[2]) if node[2]
      statements = node[3][1]
      if base.is_a?(Class) && !@unknown_mixin
        statements.each do |statement|
          called, arguments, receiver = call_of(statement.first == :method_add_block ? statement[1] : statement)
          next if called.nil? || receiver || QUEUE.include?(called[1]) || @named.include?(called[1]) && !base.respond_to?(called[1], true)
          if base.respond_to?(called[1], true)
            count(base.method(called[1]), called[1], arguments, called[2][0])
          else
            report(called[2][0], "#{base} has no '#{called[1]}', and no installed library adds it#{instead(called[1], base.public_methods(true) - Object.methods)}")
          end
        end
        migration(statements) if base <= ActiveRecord::Migration
      end
      each_child(node[3]) { |child| walk(child) }
    end

    # Calls without a receiver in a migration reach the database adapter.
    def migration(node)
      adapter = ActiveRecord::ConnectionAdapters::AbstractAdapter
      if %i[command method_add_arg].include?(node.first)
        called, arguments, receiver = call_of(node)
        if called && receiver.nil? && !@named.include?(called[1])
          known = [ActiveRecord::Migration, adapter].find { |owner| owner.method_defined?(called[1]) || owner.private_method_defined?(called[1]) }
          known ? count(known.instance_method(called[1]), called[1], arguments, called[2][0]) : report(called[2][0], "a migration has no '#{called[1]}'#{instead(called[1], adapter.instance_methods)}")
        end
      end
      each_child(node) { |child| migration(child) }
    end

    # Blocks whose calls go to one known object: table definitions and routes.
    def block_methods(called, block)
      case called[1]
      when 'create_table', 'change_table', 'create_join_table'
        variable = block.dig(1, 1, 1, 0, 1)
        methods_on(block, variable, table_methods, 'a table definition') if variable.is_a?(String)
      when 'draw' then routes(block)
      end
    end

    def table_methods
      @table_methods ||= begin
        %w[postgresql mysql sqlite3].each { |name| require "active_record/connection_adapters/#{name}/schema_definitions" }
        adapters = ActiveRecord::ConnectionAdapters
        [adapters::TableDefinition, adapters::Table, adapters::PostgreSQL::TableDefinition, adapters::PostgreSQL::Table, adapters::MySQL::TableDefinition, adapters::MySQL::Table].flat_map(&:instance_methods).to_set
      end
    end

    def methods_on(node, variable, known, title)
      called, _, receiver = call_of(node)
      if called && receiver && receiver.first == :var_ref && receiver.dig(1, 1) == variable && !known.include?(called[1].to_sym)
        report(called[2][0], "#{title} has no '#{called[1]}'#{instead(called[1], known - Object.instance_methods)}")
      end
      each_child(node) { |child| methods_on(child, variable, known, title) }
    end

    def routes(node)
      mapper = ActionDispatch::Routing::Mapper
      return if node.first == :method_add_block && %w[direct resolve].include?(call_of(node[1])&.dig(0, 1))  # these build an address
      if %i[command method_add_arg].include?(node.first)
        called, _, receiver = call_of(node)
        report(called[2][0], "routes have no '#{called[1]}', and no installed library adds it#{instead(called[1], mapper.instance_methods(true) - Object.instance_methods)}") if called && receiver.nil? && !mapper.method_defined?(called[1]) && !@named.include?(called[1])
      end
      each_child(node) { |child| routes(child) }
    end

    def constant_name(node)
      return unless node?(node)
      case node.first
      when :var_ref, :const_ref, :top_const_ref, :var_field then node[1][1] if node[1].first == :@const
      when :const_path_ref, :const_path_field then (left = constant_name(node[1])) && "#{left}::#{node[2][1]}"
      end
    end

    def resolve(node)
      name = constant_name(node) or return
      return if own?(node)
      named(name)
    end

    def named(name)
      name&.split('::')&.inject(Object) { |owner, part| holds?(owner, part) ? owner.const_get(part) : (return nil) }
    rescue NameError, LoadError
      nil
    end

    def holds?(owner, part)
      owner.is_a?(Module) && (owner == Object ? owner.const_defined?(part) : (owner.ancestors - Object.ancestors).any? { |item| item.const_defined?(part, false) })
    end

    # A constant may hold nil, or be in a file that Rails loads when it is first used.
    def exists?(names)
      owner = names.length == 1 ? Object : named(names[0..-2].join('::'))
      return true if holds?(owner, names.last)
      return false unless @rails
      path = names.join('::').underscore
      !$LOAD_PATH.resolve_feature_path(path).nil? || Rails::Engine.subclasses.any? { |engine| Dir.exist?(engine.root) && !Dir.glob("#{engine.root}/app/{*,*/concerns}/#{path}{.rb,/}").empty? }
    end

    # Whether the file itself makes or reopens this constant, so that it may hold more than Ruby knows.
    def own?(node) = constant_name(node)&.split('::')&.any? { |part| @defined.include?(part) }

    def text_of(node) = node.is_a?(Array) && node.first == :string_literal && node.dig(1, 1, 0) == :@tstring_content && node[1].length == 2 ? node.dig(1, 1, 1) : nil

    # Every method name that exists now. Without Rails only: an app's own columns are methods too.
    def method_names
      return if @rails
      names = @named.dup
      ObjectSpace.each_object(Module) do |owner|
        next if owner.name.to_s.match?(/\A(?:PoiCheck|Ripper|DidYouMean|ErrorHighlight|SyntaxSuggest|Gem|RubyVM)\b/)
        [owner, owner.singleton_class].each { |item| (item.instance_methods(false) + item.private_instance_methods(false)).each { |name| names << name.name } }
      end
      names
    end

    def instead(name, names)
      close = DidYouMean::SpellChecker.new(dictionary: names.to_a.map(&:to_s).grep_v(/\A_/)).correct(name).first(3)
      close.empty? ? '' : "; did you mean #{close.map { |item| "'#{item}'" }.join(', ')}?"
    end
  end

  def self.main(path, *libraries)
    $stdout.set_encoding('UTF-8')
    source = File.read(path, encoding: 'UTF-8')
    if libraries.include?('rails')
      begin
        require 'rails/all'
        require 'active_support/all'
        require 'rails-html-sanitizer'
        # Rails adds these when an app starts.
        ActiveRecord::Base.include(ActiveStorage::Attached::Model, ActionText::Attribute)
      rescue LoadError => error
        puts "Rails does not start here: #{error.message}"
        return 75
      end
    end
    problems = Source.new(source, libraries.include?('rails')).problems
    print problems.join("\n")
    problems.empty? ? 0 : 1
  end
end

exit PoiCheck.main(*ARGV)
