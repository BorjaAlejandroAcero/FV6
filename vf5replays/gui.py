"""Interfaz de escritorio Tk; usa el mismo núcleo que la CLI."""
from .i18n import gettext as tr
from functools import wraps
from calendar import Calendar
from datetime import date
from pathlib import Path
import re
import sqlite3
import tkinter as tk
from tkinter import filedialog, font, messagebox, simpledialog, ttk

from .core import MAX_RECORDS, ReplayError, import_entries
from .games import DEFAULT_GAME, UNKNOWN_GAME_BUILD
from .gui_theme import apply_theme, ACCENT, ALTERNATE_ROW, BACKGROUND, PANEL, READING_COLORS, SELECTED_ROW, TEXT
from .rules import matches_rules
from .stages import matches_stage, stage_label
from .discovery import discover_import_targets, has_steam_game_manifest, is_steam_downloads
from .exchange import (entries_from_dat, entries_from_data, write_dat, read_collection, write_collection,
                       ensure_collection_csv, set_collection_review)
from .library import Library, default_library_path
from .review_csv import write_csv, load_csv, review_values
from .player_search import PlayerNameIndex, non_latin_letters
from .metadata import matches, normalized, rank_label, date_label, matches_details, replay_datetime


try:
    from .training_ui import show_training
except ModuleNotFoundError as exc:
    if exc.name != f'{__package__}.training_ui':
        raise
    show_training = None


REPLAY_COLUMNS = ('index', 'players', 'characters', 'date', 'winner', 'resultado', 'notas')


def parse_filter_date(value):
    value = value.strip()
    if not value:
        return None
    if re.fullmatch(r"[0-9]{4}", value):
        value += "-01-01"
    elif re.fullmatch(r"[0-9]{2}-[0-9]{2}", value):
        value = f"{date.today().year}-{value}"
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError(value)
    return date.fromisoformat(value)


class DateCalendar(simpledialog.Dialog):
    def __init__(self, parent, day):
        self.month = day.replace(day=1)
        super().__init__(parent, tr('Elegir fecha'))

    def body(self, master):
        self.days = ttk.Frame(master)
        self.days.pack()
        self.draw_month()

    def buttonbox(self):
        ttk.Button(self, text=tr('Cancelar'), command=self.cancel).pack(pady=(0, 8))
        self.bind('<Escape>', self.cancel)

    def draw_month(self):
        for child in self.days.winfo_children():
            child.destroy()
        ttk.Button(self.days, text='‹', width=3,
                   command=lambda: self.move_month(-1)).grid(row=0, column=0)
        ttk.Label(self.days, text=self.month.isoformat()[:7]).grid(row=0, column=1, columnspan=5)
        ttk.Button(self.days, text='›', width=3,
                   command=lambda: self.move_month(1)).grid(row=0, column=6)
        weekdays = (tr('Lu'), tr('Ma'), tr('Mi'), tr('Ju'), tr('Vi'), tr('Sá'), tr('Do'))
        for column, label in enumerate(weekdays):
            ttk.Label(self.days, text=label).grid(row=1, column=column)
        for row, week in enumerate(Calendar().monthdayscalendar(self.month.year, self.month.month), start=2):
            for column, day in enumerate(week):
                if day:
                    ttk.Button(self.days, text=str(day), width=3,
                               command=lambda day=day: self.select_day(day)).grid(row=row, column=column)

    def move_month(self, step):
        year, month = divmod(self.month.year * 12 + self.month.month - 1 + step, 12)
        if 1 <= year <= 9999:
            self.month = date(year, month + 1, 1)
            self.draw_month()

    def select_day(self, day):
        self.result = self.month.replace(day=day)
        self.cancel()


def action(function):
    @wraps(function)
    def run(self, *args, **kwargs):
        try:
            return function(self, *args, **kwargs)
        except (ReplayError, OSError, sqlite3.Error) as exc:
            messagebox.showerror(tr('No se pudo completar'), str(exc), parent=self.root)
    return run


class ResponsiveToolbar(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self.grid_propagate(False)
        self.columnconfigure(0, weight=1)
        self.buttons = []
        self.hidden = []
        self.pending_layout = None
        self.more = ttk.Menubutton(self, text=tr('Más acciones'))
        self.menu = tk.Menu(self.more, tearoff=False, postcommand=self.populate_menu)
        self.more.configure(menu=self.menu)
        self.bind('<Configure>', lambda _: self.schedule_layout())

    def schedule_layout(self):
        if self.pending_layout is None:
            self.pending_layout = self.after_idle(self.fit)

    def fit(self):
        self.pending_layout = None
        if not self.buttons:
            return
        self.configure(height=max(button.winfo_reqheight() for button in [*self.buttons, self.more]))
        widths = [button.winfo_reqwidth() + 8 for button in self.buttons]
        available = self.winfo_width()
        visible = len(widths)
        if sum(widths) > available:
            remaining = available - self.more.winfo_reqwidth() - 8
            visible = 0
            for width in widths:
                if width > remaining:
                    break
                remaining -= width
                visible += 1
        self.hidden = self.buttons[visible:]
        for index, button in enumerate(self.buttons, start=1):
            if index <= visible:
                button.grid(row=0, column=index, padx=4)
            else:
                button.grid_remove()
        if self.hidden:
            self.more.grid(row=0, column=visible + 1, padx=4)
        else:
            self.more.grid_remove()

    def populate_menu(self):
        self.menu.delete(0, 'end')
        for button in self.hidden:
            label = button.cget('text')
            state = 'disabled' if button.instate(('disabled',)) else 'normal'
            if isinstance(button, ttk.Menubutton):
                self.menu.add_cascade(label=label, menu=button.cget('menu'), state=state)
            else:
                self.menu.add_command(label=label, command=button.invoke, state=state)


class Application:
    def __init__(self, root: tk.Tk, library_path: Path, *, initialize_downloads=False):
        self.root = root
        first_launch = initialize_downloads and not library_path.exists()
        self.library = Library(library_path)
        self.settings_library = self.library
        if first_launch:
            self.settings_library.set_desktop_setting('initial_downloads_pending', True)
        self.current = []
        self.library_view = False
        self.bundle_path = None
        self.dat_view = False
        self.steam_downloads_view = False
        self.review_target = None
        self.source = ''
        self.filters_open = False
        self.sort_column = None
        self.sort_descending = False
        apply_theme(root)
        root.title('FV // 6 · ' + tr('Ficheros Versus: Sistema de Estadísticas e Intercambio de Sesiones'))
        icon = Path(__file__).with_name('data') / 'FV6.png'
        if icon.is_file():
            root.iconphoto(True, tk.PhotoImage(master=root, file=str(icon)))
        root.geometry('1120x680')
        root.minsize(960, 540)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        self.search = tk.StringVar()
        self.user = tk.StringVar()
        self.winner = tk.StringVar()
        self.character = tk.StringVar()
        self.character_choices = {}
        self.stage = tk.StringVar()
        self.stage_choices = {}
        self.date_from = tk.StringVar()
        self.date_to = tk.StringVar()
        self.rank_min = tk.StringVar()
        self.rank_max = tk.StringVar()
        self.rank_choices = {}
        self.rule_vars = {key: tk.StringVar() for key in ('round_time', 'rounds_to_win', 'recorded_rounds')}
        self.rule_choices = {}
        self.location = tk.StringVar(value=tr('Abre un archivo DAT, un bundle o el almacén.'))
        self.view_title = tk.StringVar(value=tr('Repeticiones'))
        self.result_count = tk.StringVar()
        self.selection_count = tk.StringVar()
        self.filter_caption = tk.StringVar()
        self.selection_title = tk.StringVar(value=tr('Selecciona un combate'))
        self.selection_result = tk.StringVar()
        self.notes_hint = tk.StringVar()

        main = ttk.Frame(root, padding=(16, 12))
        main.grid(row=0, column=0, sticky='nsew')
        main.columnconfigure(0, weight=1)
        main.rowconfigure(4, weight=1)

        heading = ttk.Frame(main)
        heading.grid(row=0, column=0, sticky='ew', pady=(0, 12))
        heading.columnconfigure(1, weight=1)
        ttk.Label(heading, textvariable=self.view_title, style='Heading.TLabel').grid(row=0, column=0, sticky='w')
        self.toolbar = toolbar = ResponsiveToolbar(heading)
        toolbar.grid(row=0, column=1, sticky='ew', padx=(8, 0))
        library_button = ttk.Button(toolbar, text=tr('Ir al almacén'), command=self.show_library)
        downloads_button = ttk.Button(toolbar, text=tr('Descargadas VF'), command=self.open_downloads)
        open_button = ttk.Button(toolbar, text=tr('Abrir'), command=self.open_file)
        self.import_button = ttk.Button(toolbar)
        self.export_button, _ = self.menu_button(toolbar, tr('Exportar'), None, (
            (tr('A bundle'), self.export),
            (tr('A archivo DAT'), lambda: self.export(as_dat=True)),
        ))
        results_button, self.results_menu = self.menu_button(toolbar, tr('Resultados y Notas'), None, (
            (tr('Crear CSV…'), self.export_csv),
            (tr('Importar CSV…'), self.import_csv),
        ))
        toolbar.buttons = [library_button, downloads_button, open_button, self.import_button,
                           self.export_button, results_button]
        self.training_button = None
        if show_training is not None:
            command = action(show_training).__get__(self)
            self.training_button = ttk.Button(toolbar, text=tr('Crear entrenamiento'), command=command)
            toolbar.buttons.append(self.training_button)

        search_row = ttk.Frame(main)
        search_row.grid(row=1, column=0, sticky='ew', pady=(0, 6))
        search_row.columnconfigure(1, weight=1)
        ttk.Label(search_row, text=tr('Buscar')).grid(row=0, column=0, padx=(0, 10))
        self.search_box = ttk.Entry(search_row, textvariable=self.search)
        self.search_box.grid(row=0, column=1, sticky='ew')
        self.search_hint = ttk.Label(self.search_box, style='SearchHint.TLabel',
                                     text=tr('Jugador o personaje · busca en ambos lados del combate'))
        self.search_hint.bind('<Button-1>', lambda _: self.search_box.focus_set())
        self.search_box.bind('<FocusIn>', lambda _: self.update_search_hint())
        self.search_box.bind('<FocusOut>', lambda _: self.update_search_hint())
        self.search.trace_add('write', lambda *_: self.update_search_hint())
        self.search_suggestions = tk.Frame(self.search_box, background=PANEL)
        self.suggestion_names = ()
        self.suggestion_index = None
        self.update_search_hint()
        ttk.Button(search_row, textvariable=self.filter_caption, command=self.toggle_filters).grid(row=0, column=2, padx=8)
        ttk.Button(search_row, text=tr('Seleccionar todos'), command=self.select_all).grid(row=0, column=3, padx=(0, 8))
        ttk.Button(search_row, text=tr('Quitar selección'), command=self.clear_selection).grid(row=0, column=4)
        self.filter_body = ttk.Frame(main, padding=(4, 4))
        self.filter_body.grid(row=2, column=0, sticky='ew')
        for col in range(4):
            self.filter_body.columnconfigure(col, weight=1)
        self.date_entries = {}
        self.detail_boxes = {}
        self.rule_boxes = {}
        specs = (
            ('user', tr('Usuario'), self.user, 22),
            ('character', tr('Personaje o código'), self.character, 18),
            ('stage', tr('Escenario'), self.stage, 22),
            ('date_from', tr('Fecha desde (aaaa-mm-dd)'), self.date_from, 12),
            ('date_to', tr('Fecha hasta (aaaa-mm-dd)'), self.date_to, 12),
            ('rank_min', tr('Rango desde'), self.rank_min, 20),
            ('rank_max', tr('Rango hasta'), self.rank_max, 20),
            ('round_time', tr('Tiempo por round'), self.rule_vars['round_time'], 18),
            ('rounds_to_win', tr('Rounds para ganar'), self.rule_vars['rounds_to_win'], 18),
            ('recorded_rounds', tr('Rounds disputados'), self.rule_vars['recorded_rounds'], 18),
            ('winner', tr('Ganador'), self.winner, 18))
        for index, (key, label, variable, width) in enumerate(specs):
            field = ttk.Frame(self.filter_body)
            field.grid(row=index // 4, column=index % 4, sticky='ew', padx=4, pady=4)
            field.columnconfigure(0, weight=1)
            ttk.Label(field, text=label, style='Muted.TLabel').grid(row=0, column=0, sticky='w', pady=(0, 4))
            if key in ('date_from', 'date_to'):
                entry = ttk.Entry(field, textvariable=variable, width=width, style='Date.TEntry')
                entry.grid(row=1, column=0, sticky='ew')
                self.date_entries[key] = entry
                ttk.Button(field, text=tr('Calendario…'), style='Chip.TButton',
                           command=lambda var=variable: self.choose_date(var)).grid(row=1, column=1)
                continue
            widget = ttk.Combobox(field, textvariable=variable, width=width,
                                  state='normal' if key in ('user', 'character') else 'readonly')
            widget.grid(row=1, column=0, sticky='ew')
            if key == 'user':
                self.user_box = widget
            elif key == 'character':
                self.character_box = widget
            elif key == 'stage':
                self.stage_box = widget
            elif key == 'winner':
                self.winner_box = widget
            elif key in self.rule_vars:
                self.rule_boxes[key] = widget
            else:
                self.detail_boxes[key] = widget
        ttk.Button(self.filter_body, text=tr('Limpiar filtros'), command=self.clear_filters).grid(
            row=2, column=3, sticky='se', padx=4, pady=4)
        self.filter_body.grid_remove()
        self.filter_chips = ttk.Frame(main)
        table = ttk.Frame(main)
        table.grid(row=4, column=0, sticky='nsew')
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.column_labels = dict(zip(REPLAY_COLUMNS, (
            tr('N.º'), tr('Jugadores'), tr('Personajes'), tr('Fecha y hora'), tr('Ganador'), tr('Resultado'), tr('Notas'))))
        self.table = ttk.Treeview(table, columns=REPLAY_COLUMNS, show='headings', selectmode='extended')
        for column, width in zip(REPLAY_COLUMNS, (45, 250, 145, 150, 155, 85, 60)):
            self.table.heading(column, text=self.column_labels[column], command=lambda col=column: self.sort_by(col))
            self.table.column(column, width=width, minwidth=45, stretch=column in ('players', 'winner', 'notas'))
        self.table.tag_configure('alternate', background=ALTERNATE_ROW)
        self.reading_cells = {}
        self.reading_redraw = None
        self.table.grid(row=0, column=0, sticky='nsew')
        vertical = ttk.Scrollbar(table, orient='vertical', command=self.table.yview)
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal = ttk.Scrollbar(table, orient='horizontal', command=self.table.xview)
        horizontal.grid(row=1, column=0, sticky='ew')
        def update_scrollbar(scrollbar, first, last):
            scrollbar.set(first, last)
            self.position_result_editor()
            self.schedule_reading_cells()

        self.table.configure(
            yscrollcommand=lambda first, last: update_scrollbar(vertical, first, last),
            xscrollcommand=lambda first, last: update_scrollbar(horizontal, first, last))
        self.table.bind('<Configure>', lambda _: self.schedule_reading_cells())
        self.table.bind('<Configure>', lambda _: self.position_result_editor(), add='+')
        self.table.bind('<B1-Motion>', lambda _: self.schedule_reading_cells(), add='+')
        self.table.bind('<ButtonRelease-1>', lambda _: self.schedule_reading_cells(), add='+')
        self.table.bind('<<TreeviewSelect>>', lambda _: self.update_status())
        self.table.bind('<Button-3>', self.player_menu)
        inspector = ttk.Frame(main, padding=(0, 8, 0, 0))
        inspector.grid(row=5, column=0, sticky='ew')
        inspector.columnconfigure(0, weight=1)
        tabs_bar = ttk.Frame(inspector)
        tabs_bar.grid(row=0, column=0, sticky='ew')
        self.review_tabs = tabs = ttk.Notebook(inspector, style='Review.TNotebook')
        tabs.grid(row=1, column=0, sticky='ew')
        notes_tab = ttk.Frame(tabs)
        details_tab = ttk.Frame(tabs)
        tabs.add(notes_tab, text=tr('Notas'))
        tabs.add(details_tab, text=tr('Detalles'))
        notes_button = ttk.Button(tabs_bar, text=tr('Notas'), command=lambda: tabs.select(notes_tab))
        notes_button.pack(side='left', padx=(0, 4))

        def update_tabs(_):
            notes_button.configure(style='Active.Tab.TButton' if tabs.select() == str(notes_tab) else 'TButton')

        tabs.bind('<<NotebookTabChanged>>', update_tabs)
        self.notes_tab = notes_tab
        self.notes_text = self.make_readonly_text(notes_tab)
        self.details_text = self.make_readonly_text(details_tab)
        edit_controls = ttk.Frame(tabs_bar)
        edit_controls.pack(side='left')
        self.edit_review_button = ttk.Button(edit_controls, text=tr('Editar resultado y notas…'), command=self.edit_review)
        self.edit_review_button.grid(row=0, column=0)
        self.result_editor = ttk.Entry(self.table)
        self.result_editor.bind('<Return>', lambda _: self.save_review())
        self.review_actions = ttk.Frame(edit_controls)
        self.review_actions.grid(row=0, column=0)
        ttk.Button(self.review_actions, text=tr('Guardar cambios'), style='Accent.TButton',
                   command=self.save_review).pack(side='left')
        ttk.Button(self.review_actions, text=tr('Cancelar'),
                   command=self.cancel_review).pack(side='left', padx=4)
        self.review_actions.grid_remove()
        ttk.Label(tabs_bar, textvariable=self.selection_result, foreground=ACCENT).pack(side='right')
        ttk.Label(tabs_bar, textvariable=self.selection_title, style='Muted.TLabel').pack(side='right', padx=10)
        ttk.Label(inspector, textvariable=self.notes_hint, style='Muted.TLabel').grid(row=2, column=0, sticky='w')

        footer = ttk.Frame(main)
        footer.grid(row=6, column=0, sticky='ew', pady=(4, 0))
        footer.columnconfigure(0, weight=1)
        ttk.Label(footer, textvariable=self.location, style='Muted.TLabel', wraplength=540).grid(row=0, column=0, sticky='w')
        ttk.Label(footer, textvariable=self.result_count, style='Muted.TLabel').grid(row=0, column=1, padx=8)
        ttk.Label(footer, textvariable=self.selection_count, style='Muted.TLabel').grid(row=0, column=2, padx=8)
        self.selection_limit_hint = ttk.Label(
            footer, text=tr('No se pueden añadir al JUEGO de una vez.'),
            style='Small.Muted.TLabel')
        self.selection_limit_hint.grid(row=1, column=1, columnspan=2, sticky='e', padx=8)
        _, self.more_menu = self.menu_button(footer, tr('Más'), 3, (
            (tr('Añadir versión…'), self.add_build),
            (tr('Elegir almacén…'), self.choose_library),
            (tr('Respaldar almacén…'), self.backup),
            (tr('Guardar en el almacén'), self.save),
            (tr('Detalles'), lambda: tabs.select(details_tab)),
        ))
        for variable in (self.search, self.user, self.winner, self.character, self.stage, self.date_from,
                         self.date_to, self.rank_min, self.rank_max, *self.rule_vars.values()):
            variable.trace_add('write', lambda *_: self.refresh())
        root.bind('<Control-f>', lambda _: self.search_box.focus_set())
        root.bind('<Escape>', lambda _: self.clear_selection())
        self.show_library()
        if initialize_downloads and self.settings_library.desktop_setting('initial_downloads_pending'):
            root.after_idle(self.import_initial_downloads)

    @staticmethod
    def menu_button(parent, label, column, commands):
        button = ttk.Menubutton(parent, text=label)
        menu = tk.Menu(button, tearoff=False)
        for text, command in commands:
            menu.add_command(label=text, command=command)
        button.configure(menu=menu)
        if column is not None:
            button.grid(row=0, column=column, padx=4)
        return button, menu

    def update_search_hint(self):
        self.search_hint.place_forget()
        self.search_suggestions.place_forget()
        if self.search.get() or self.search_box.instate(('focus',)):
            self.search_box.configure(style='TEntry')
            return
        count = len(self.search_suggestions.winfo_children())
        self.search_box.configure(style='Tall.TEntry' if count > 1 else 'TEntry')
        hint = self.search_suggestions if count else self.search_hint
        hint.place(x=8, rely=0.5, relwidth=1, width=-16, anchor='w')

    def player_suggestion(self, name):
        if not non_latin_letters(name):
            return None
        if self.suggestion_index is None:
            self.suggestion_index = PlayerNameIndex.local()
        return self.suggestion_index.suggestion(name)

    def update_search_suggestions(self, manifest):
        names = tuple(p.get('name') or '' for p in sorted(
            manifest.get('players', []), key=lambda player: player['side'])) if manifest else ()
        if names == self.suggestion_names:
            return
        self.suggestion_names = names
        for child in self.search_suggestions.winfo_children():
            child.destroy()
        statuses = {'confirmed': tr('documentada'), 'proposed': tr('propuesta'), 'ambiguous': tr('ambigua')}
        for name in names:
            suggestion = self.player_suggestion(name)
            if suggestion is None:
                continue
            message = (tr('Lectura para revisar: {name} → {reading} · {status}') if suggestion.status == 'ambiguous'
                       else tr('Puedes buscar: {name} → {reading} · {status}'))
            label = ttk.Label(self.search_suggestions, text=message.format(
                name=name, reading=suggestion.text, status=statuses[suggestion.status]),
                style=f'{suggestion.status}.SearchHint.TLabel')
            label.pack(fill='x')
            label.bind('<Button-1>', lambda _: self.search_box.focus_set())
        self.update_search_hint()

    def schedule_reading_cells(self):
        if self.reading_redraw is None:
            self.reading_redraw = self.table.after_idle(self.draw_reading_cells)

    def draw_reading_cells(self):
        self.reading_redraw = None
        measure = font.nametofont('TkDefaultFont', root=self.root).measure
        selected = set(self.table.selection())
        rendered = set()
        visible = dict.fromkeys(self.table.identify_row(y) for y in range(0, self.table.winfo_height(), 10))
        for item in visible:
            if not item:
                continue
            bounds = self.table.bbox(item, 'players')
            if not bounds:
                continue
            x, y, width, height = bounds
            if (x < 0 or x + width >= self.table.winfo_width()
                    or self.table.identify_row(y + height // 2) != item):
                continue
            names, _ = self.player_labels(self.current[int(item)][0])
            separator = tr(' vs ')
            free = width - measure(separator.join(names)) - 8
            readings = []
            for name in names:
                suggestion = self.player_suggestion(name) if free > 0 else None
                label = f' ({suggestion.text})' if suggestion else ''
                if label and measure(label) <= free:
                    free -= measure(label)
                    readings.append((label, READING_COLORS[suggestion.status]))
                else:
                    readings.append(('', TEXT))
            if not any(label for label, _ in readings):
                continue
            rendered.add(item)
            canvas = self.reading_cells.get(item)
            if canvas is None:
                canvas = self.new_reading_cell()
                self.reading_cells[item] = canvas
            alternate = 'alternate' in self.table.item(item, 'tags')
            background = SELECTED_ROW if item in selected else ALTERNATE_ROW if alternate else BACKGROUND
            canvas.configure(background=background)
            canvas.delete('all')
            foreground = '#ffffff' if item in selected else TEXT
            offset = 4
            for text, color in ((names[0], foreground), readings[0], (separator, foreground),
                                (names[1], foreground), readings[1]):
                canvas.create_text(offset, height / 2, text=text, anchor='w', fill=color, font='TkDefaultFont')
                offset += measure(text)
            canvas.place(x=x, y=y, width=width, height=height)
        for item in self.reading_cells.keys() - rendered:
            self.reading_cells.pop(item).destroy()

    def new_reading_cell(self):
        canvas = tk.Canvas(self.table, highlightthickness=0, borderwidth=0, takefocus=False)

        def forward(event, sequence, **options):
            self.table.event_generate(sequence, x=canvas.winfo_x() + event.x,
                                      y=canvas.winfo_y() + event.y, state=event.state, **options)
            return 'break'

        canvas.bind('<ButtonPress>', lambda event: forward(event, f'<ButtonPress-{event.num}>', time=event.time))
        canvas.bind('<ButtonRelease>', lambda event: forward(event, f'<ButtonRelease-{event.num}>', time=event.time))
        canvas.bind('<Motion>', lambda event: forward(event, '<Motion>'))
        canvas.bind('<MouseWheel>', lambda event: forward(event, '<MouseWheel>', delta=event.delta))
        return canvas

    @staticmethod
    def make_readonly_text(parent):
        parent.rowconfigure(0, weight=1)
        parent.columnconfigure(0, weight=1)
        text = tk.Text(parent, wrap='word', width=32, height=4, padx=8, pady=6,
                       relief='solid', borderwidth=1, font=('TkDefaultFont', 11), state='disabled')
        scroll = ttk.Scrollbar(parent, orient='vertical', command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        text.grid(row=0, column=0, sticky='nsew')
        scroll.grid(row=0, column=1, sticky='ns')
        return text

    @staticmethod
    def replace_text(widget, value):
        widget.configure(state='normal')
        widget.delete('1.0', 'end')
        widget.insert('1.0', value)
        widget.configure(state='disabled')

    def filter_fields(self):
        return ((tr('Usuario'), self.user), (tr('Ganador'), self.winner), (tr('Personaje'), self.character),
                (tr('Escenario'), self.stage), (tr('Desde'), self.date_from),
                (tr('Hasta'), self.date_to), (tr('Rango desde'), self.rank_min),
                (tr('Rango hasta'), self.rank_max),
                (tr('Tiempo'), self.rule_vars['round_time']),
                (tr('Rounds para ganar'), self.rule_vars['rounds_to_win']),
                (tr('Rounds disputados'), self.rule_vars['recorded_rounds']))

    def toggle_filters(self):
        self.filters_open = not self.filters_open
        if self.filters_open:
            self.filter_body.grid()
        else:
            self.filter_body.grid_remove()
        self.update_filter_summary()

    def update_filter_summary(self):
        active = [(label, variable) for label, variable in self.filter_fields() if variable.get()]
        self.filter_caption.set(tr('{arrow} Filtros avanzados · {count} activos').format(
            arrow='▾' if self.filters_open else '▸', count=len(active)))
        if active:
            self.filter_chips.grid(row=3, column=0, sticky='ew', pady=(0, 4))
        else:
            self.filter_chips.grid_remove()
        for child in self.filter_chips.winfo_children():
            child.destroy()
        for index, (label, variable) in enumerate(active):
            # Wrap chips into rows so long labels never hide adjacent actions.
            chip = ttk.Button(self.filter_chips,
                text=tr('{label}: {value} ×').format(label=label, value=variable.get()),
                command=lambda var=variable: var.set(''), style='Chip.TButton')
            chip.grid(row=index // 3, column=index % 3, sticky='w', padx=(0, 6), pady=2)
        self.update_status()

    def clear_selection(self):
        self.table.selection_remove(*self.table.selection())
        self.update_status()

    @staticmethod
    def player_labels(manifest):
        players = {p['side']: p for p in manifest.get('players', [])}
        names, characters = [], []
        for side in (1, 2):
            player = players.get(side, {})
            names.append(player.get('name') or tr('Desconocido'))
            code = player.get('characterCode')
            characters.append(player.get('character') or (
                tr('Código {code}').format(code=code) if code is not None else tr('Desconocido')))
        return names, characters

    @staticmethod
    def winner_name(names, result):
        if isinstance(result, str):
            first, _, second = result.partition('-')
            if first.isdecimal() and second.isdecimal() and len(first) <= 2 and len(second) <= 2:
                scores = int(first), int(second)
                if scores[0] != scores[1]:
                    return names[scores.index(max(scores))]
        return ''

    @classmethod
    def details_for(cls, manifest):
        unknown = tr('Desconocido')
        names, characters = cls.player_labels(manifest)
        players = {p['side']: p for p in manifest.get('players', [])}
        source = manifest.get('source') or {}
        rules = manifest.get('matchRules') or {}
        lines = [tr('Juego: {value}').format(value=manifest.get('gameId', DEFAULT_GAME.id)),
                 tr('Versión: {value}').format(value=manifest.get('gameBuild')
                                                if manifest.get('gameBuild') not in (None, UNKNOWN_GAME_BUILD)
                                                else unknown),
                 tr('Plataforma: {value}').format(value=source.get('platform', unknown)), '',
                 tr('Fecha y hora local: {value}').format(value=date_label(manifest)),
                 tr('Escenario: {value}').format(value=stage_label(manifest.get('stage') or {})), '']
        for side in (1, 2):
            lines.extend([tr('Jugador {side}: {name}').format(side=side, name=names[side-1]),
                          tr('Personaje: {value}').format(value=characters[side-1]),
                          tr('Rango: {value}').format(value=rank_label(players.get(side, {}))), ''])
        for label, field in ((tr('Tiempo por round (s)'), 'roundTimeSeconds'),
                             (tr('Rounds para ganar'), 'roundsToWin'),
                             (tr('Rounds disputados'), 'recordedRounds')):
            value = rules.get(field)
            lines.append(tr('{label}: {value}').format(label=label, value=value if value is not None else unknown))
        if rules.get('status') == 'provisional':
            lines.append(tr('Lectura de reglas provisional.'))
        if manifest.get('training'):
            lines.extend(['', tr('Variante de entrenamiento')])
        lines.extend(['', tr('Archivo de origen: {value}').format(value=source.get('fileName', unknown)),
                      tr('Índice original (desde 0): {value}').format(value=source.get('physicalIndex', unknown))])
        return '\n'.join(lines)

    def update_inspector(self):
        selection = self.table.selection()
        self.update_search_suggestions(self.current[int(selection[0])][0] if len(selection) == 1 else None)
        editable = len(selection) == 1 and (self.library_view or self.bundle_path is not None or self.dat_view)
        self.edit_review_button.configure(state='normal' if editable else 'disabled')
        if self.review_target is not None:
            if editable and self.review_target == (selection[0], self.current[int(selection[0])][0]['sha256']):
                self.position_result_editor()
                return
            self.close_review_editor()
        if len(selection) != 1:
            self.selection_title.set(tr('{count} combates seleccionados').format(count=len(selection))
                                     if selection else tr('Selecciona un combate'))
            self.selection_result.set('')
            self.replace_text(self.notes_text, '')
            if selection:
                versions = sorted({self.current[int(item)][0].get('gameBuild', '') for item in selection})
                details = tr('Versiones en la selección: {versions}').format(versions=', '.join(versions))
            else:
                details = tr('Los detalles aparecen al seleccionar un combate de la lista.')
            self.replace_text(self.details_text, details)
            self.notes_hint.set(tr('Las notas contienen únicamente texto de los usuarios.'))
            return
        manifest = self.current[int(selection[0])][0]
        names, _ = self.player_labels(manifest)
        self.selection_title.set(tr('{first} vs {second}').format(first=names[0], second=names[1]))
        review = manifest.get('review') or {}
        result = review.get('resultado') or tr('Pendiente')
        self.selection_result.set(tr('Resultado · {result}').format(result=result))
        self.replace_text(self.notes_text, review.get('notas') or tr('Este combate todavía no tiene notas.'))
        self.replace_text(self.details_text, self.details_for(manifest))
        if self.dat_view:
            self.notes_hint.set(tr('Exporta los resultados y notas para conservarlos fuera del DAT.'))
        else:
            self.notes_hint.set(tr('Las notas cambian al seleccionar otro combate.') if editable else
                                tr('Guarda el combate en el almacén para editar su resultado y notas.'))

    def reload_library(self, selected_hashes=()):
        self.reload_entries([(manifest, None) for manifest in self.library.list()], selected_hashes)

    def reload_entries(self, entries, selected_hashes):
        self.current = entries
        self.update_filter_choices()
        self.refresh()
        selected = [str(index) for index, (manifest, _) in enumerate(self.current)
                    if manifest['sha256'] in selected_hashes and self.table.exists(str(index))]
        if selected:
            self.table.selection_set(selected)
            self.table.focus(selected[0])
            self.table.see(selected[0])
        self.update_status()

    @action
    def edit_review(self):
        if not self.library_view and self.bundle_path is None and not self.dat_view:
            raise ReplayError(tr('Abre el combate desde el almacén para editar resultado y notas.'))
        selection = self.table.selection()
        if len(selection) != 1:
            raise ReplayError(tr('Selecciona un solo combate para editar resultado y notas.'))
        item = selection[0]
        digest = self.current[int(item)][0]['sha256']
        if self.bundle_path is None:
            manifest = self.selected()[0][0]
        else:
            entries = ensure_collection_csv(self.bundle_path)
            manifest = next((m for m, _ in entries if m['sha256'] == digest), None)
            if manifest is None:
                raise ReplayError(tr('El paquete cambió durante la lectura.'))
            self.bundle_review = manifest.get('review') or {}
        review = manifest.get('review') or {}
        self.review_target = (item, manifest['sha256'])
        self.result_editor.delete(0, 'end')
        self.result_editor.insert(0, review.get('resultado', ''))
        self.replace_text(self.notes_text, review.get('notas', ''))
        self.notes_text.configure(state='normal')
        self.notes_hint.set(tr('Dejar un campo vacío y guardar elimina su valor. Cancelar conserva los datos.'))
        self.review_tabs.select(self.notes_tab)
        self.edit_review_button.grid_remove()
        self.review_actions.grid()
        self.table.see(item)
        self.position_result_editor()
        if self.result_editor.place_info():
            self.result_editor.focus_set()
        else:
            self.notes_text.focus_set()

    def position_result_editor(self):
        if self.review_target is None:
            return
        bounds = self.table.bbox(self.review_target[0], 'resultado')
        if bounds:
            x, y, width, height = bounds
            self.result_editor.place(x=x, y=y, width=width, height=height)
        else:
            self.result_editor.place_forget()

    def close_review_editor(self):
        self.review_target = None
        self.result_editor.place_forget()
        self.notes_text.configure(state='disabled')
        self.review_actions.grid_remove()
        self.edit_review_button.grid()

    def cancel_review(self):
        self.close_review_editor()
        self.update_inspector()

    @action
    def save_review(self):
        if self.review_target is None:
            return
        item, digest = self.review_target
        result = self.result_editor.get()
        notes = self.notes_text.get('1.0', 'end-1c')
        if self.bundle_path is not None:
            entries = set_collection_review(self.bundle_path, digest, self.bundle_review, result, notes)
            self.close_review_editor()
            self.reload_entries(entries, [digest])
        elif self.dat_view:
            index = int(item)
            manifest, block = self.current[index]
            updated = dict(manifest)
            values = review_values(dict(resultado=result, notas=notes),
                                   recorded_rounds=(manifest.get('matchRules') or {}).get('recordedRounds'))
            if any(values.values()):
                updated['review'] = values
            else:
                updated.pop('review', None)
            self.current[index] = (updated, block)
            self.close_review_editor()
            self.update_winner_choices()
            self.refresh()
        else:
            self.library.set_review(digest, result, notes)
            self.close_review_editor()
            self.reload_library([digest])
        return True

    def clear_filters(self):
        self.search.set('')
        self.user.set("")
        self.winner.set("")
        self.character.set("")
        self.stage.set("")
        for variable in self.rule_vars.values():
            variable.set("")
        for variable in (self.date_from, self.date_to, self.rank_min, self.rank_max):
            variable.set("")

    def set_entries(self, entries, source, library_view=False, *, bundle_path=None):
        if self.review_target is not None:
            self.close_review_editor()
        self.current = entries
        self.source = source
        self.library_view = library_view
        self.bundle_path = bundle_path
        self.location.set(str(self.library.path) if library_view else source)
        kind = 'library' if library_view else 'dat' if str(source).lower().endswith('.dat') else 'bundle'
        self.dat_view = kind == 'dat'
        self.steam_downloads_view = self.dat_view and is_steam_downloads(Path(source))
        self.view_title.set(tr('Almacén') if library_view else
                            tr('Descargadas VF') if self.steam_downloads_view else
                            tr('Archivo DAT') if self.dat_view else tr('Bundle'))
        self.clear_filters()
        self.update_filter_choices()
        self.refresh()

    def choose_date(self, variable):
        try:
            day = parse_filter_date(variable.get())
        except ValueError:
            day = None
        dialog = DateCalendar(self.root, day or date.today())
        if dialog.result is not None:
            variable.set(dialog.result.isoformat())

    def date_bound(self, key):
        entry = self.date_entries.get(key)
        try:
            day = parse_filter_date(getattr(self, key).get())
        except ValueError:
            if entry is not None:
                entry.state(['invalid'])
            return None
        if entry is not None:
            entry.state(['!invalid'])
        return day

    def sort_by(self, column):
        if self.sort_column is not None:
            self.table.heading(self.sort_column, text=self.column_labels[self.sort_column])
        self.sort_descending = not self.sort_descending if self.sort_column == column else column == 'date'
        self.sort_column = column
        arrow = '▼' if self.sort_descending else '▲'
        self.table.heading(column, text=f'{self.column_labels[column]} {arrow}')
        self.refresh()
        selected = self.table.selection()
        if selected:
            self.table.see(selected[0])

    def row_sort_key(self, index, values):
        value = values[REPLAY_COLUMNS.index(self.sort_column)]
        if self.sort_column == 'date':
            return replay_datetime(self.current[index][0])
        if self.sort_column == 'resultado':
            if isinstance(value, str) and re.fullmatch(r'\d{1,2}-\d{1,2}', value):
                return tuple(map(int, value.split('-')))
            return None
        if self.sort_column == 'notas':
            return bool(value)
        return (value.casefold() or None) if isinstance(value, str) else value

    def refresh(self):
        date_from = self.date_bound('date_from')
        date_to = self.date_bound('date_to')
        selection = self.table.selection()
        self.table.delete(*self.table.get_children())
        rank_min = self.rank_choices.get(self.rank_min.get())
        rank_max = self.rank_choices.get(self.rank_max.get())
        rule_filters = {key: self.rule_choices.get(key, {}).get(variable.get())
                        for key, variable in self.rule_vars.items()}
        character = self.character.get()
        character_match = self.character_choices.get(character, character)
        winner_filter = self.winner.get()
        user, search_text = self.user.get(), self.search.get()
        catalog = PlayerNameIndex.local() if user or search_text.split() else PlayerNameIndex()
        user_query = catalog.query(user)
        search_query = catalog.query(search_text.strip())
        terms = [(normalized(term), catalog.query(term)) for term in search_text.split()]
        relevance = {}
        rows = []
        for index, (manifest, _) in enumerate(self.current):
            user_rank = user_query.replay_rank(manifest)
            if user_rank is None or not matches(manifest, character=character_match):
                continue
            if not matches_stage(manifest, self.stage_choices.get(self.stage.get())):
                continue
            if not matches_details(manifest, date_from=date_from, date_to=date_to,
                                   rank_min=rank_min, rank_max=rank_max):
                continue
            if not matches_rules(manifest, **rule_filters):
                continue
            names, characters = self.player_labels(manifest)
            search_rank = search_query.replay_rank(manifest)
            if search_rank is None:
                haystack = normalized(' '.join(names + characters))
                ranks = [query.replay_rank(manifest) if term not in haystack else 50
                         for term, query in terms]
                if any(rank is None for rank in ranks):
                    continue
                search_rank = min(ranks, default=0)
            relevance[index] = user_rank + search_rank
            review = manifest.get('review') or {}
            result = review.get('resultado', '')
            winner = self.winner_name(names, result)
            if winner_filter and winner != winner_filter:
                continue
            values = [index + 1, tr('{first} vs {second}').format(first=names[0], second=names[1]),
                      ' / '.join(characters), date_label(manifest), winner, result,
                      tr('Sí') if review.get('notas') else '']
            rows.append((index, values))
        if self.sort_column is not None:
            known = []
            unknown = []
            for index, values in rows:
                key = self.row_sort_key(index, values)
                if key is None:
                    unknown.append((index, values))
                else:
                    known.append((key, index, values))
            known.sort(key=lambda row: row[0], reverse=self.sort_descending)
            rows = [(index, values) for _, index, values in known] + unknown
        elif user or terms:
            rows.sort(key=lambda row: relevance[row[0]], reverse=True)
        for position, (index, values) in enumerate(rows):
            tags = ('alternate',) if position % 2 else ()
            self.table.insert('', 'end', iid=str(index), values=values, tags=tags)
        remaining = [item for item in selection if self.table.exists(item)]
        if remaining:
            self.table.selection_set(remaining)
        self.update_filter_summary()

    def update_winner_choices(self):
        winners = {self.winner_name(self.player_labels(manifest)[0],
                                    (manifest.get('review') or {}).get('resultado', ''))
                   for manifest, _ in self.current}
        self.winner_box.configure(values=[''] + sorted(winners - {''}, key=str.casefold))

    def update_filter_choices(self):
        self.update_winner_choices()
        players = [p for manifest, _ in self.current for p in manifest.get("players", [])]
        names = sorted({p.get("name") for p in players if p.get("name")}, key=str.casefold)
        self.user_box.configure(values=[""] + names)
        choices = {}
        for player in players:
            name = player.get("character")
            code = player.get("characterCode")
            if name:
                choices[name] = name
            elif code is not None:
                choices[tr('Código {code}').format(code=code)] = str(code)
        self.character_choices = choices
        self.character_box.configure(values=[""] + sorted(choices, key=str.casefold))
        stages = {m['stage']['code']: m['stage'] for m, _ in self.current
                  if type((m.get('stage') or {}).get('code')) is int}
        self.stage_choices = {stage_label(stage): code for code, stage in
                              sorted(stages.items(), key=lambda item: stage_label(item[1]).casefold())}
        self.stage_choices[tr('Desconocido')] = 'unknown'
        self.stage_box.configure(values=[''] + list(self.stage_choices))
        levels = sorted({p["rankLevel"] for p in players
                         if type(p.get("rankLevel")) is int and 1 <= p["rankLevel"] <= 255})
        self.rank_choices = {rank_label({"rankLevel": level}): level for level in levels}
        for key in ("rank_min", "rank_max"):
            self.detail_boxes[key].configure(values=[""] + list(self.rank_choices))

        for key, field in (("round_time", "roundTimeSeconds"),
                           ("rounds_to_win", "roundsToWin"),
                           ("recorded_rounds", "recordedRounds")):
            values = sorted({m.get("matchRules", {}).get(field) for m, _ in self.current
                             if type(m.get("matchRules", {}).get(field)) is int})
            choices = {tr('Desconocido'): "unknown"}
            for value in values:
                label = tr('{value0} s').format(value0=value) if key == "round_time" else str(value)
                if key != "recorded_rounds":
                    label += tr(' (provisional)')
                choices[label] = value
            self.rule_choices[key] = choices
            self.rule_boxes[key].configure(values=[""] + list(choices))

    def player_menu(self, event):
        item = self.table.identify_row(event.y)
        if not item:
            return
        self.table.selection_set(item)
        manifest = self.current[int(item)][0]
        menu = tk.Menu(self.root, tearoff=False)
        for player in sorted(manifest.get("players", []), key=lambda p: p["side"]):
            name = player.get("name")
            if not name:
                continue
            menu.add_command(label=tr('Buscar jugador {value0}: {value1}').format(value0=player['side'], value1=name),
                             command=lambda value=name: self.user.set(value))
            menu.add_command(label=tr('Copiar nombre al portapapeles: {value0}').format(value0=name),
                             command=lambda value=name: self.copy_player_name(value))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def copy_player_name(self, name):
        self.root.clipboard_clear()
        self.root.clipboard_append(name)

    def update_status(self):
        count = len(self.table.selection())
        self.result_count.set(tr('{visible} resultados · {total} repeticiones').format(
            visible=len(self.table.get_children()), total=len(self.current)))
        self.selection_count.set(tr('{count} seleccionadas').format(count=count))
        if count > MAX_RECORDS:
            self.selection_limit_hint.grid()
        else:
            self.selection_limit_hint.grid_remove()
        if self.training_button is not None:
            self.training_button.configure(state='normal' if count == 1 else 'disabled')
        selected_state = 'normal' if count else 'disabled'
        self.export_button.configure(state=selected_state)
        if self.steam_downloads_view:
            self.import_button.configure(text=tr('Guardar en el almacén'), command=self.save,
                                         state=selected_state)
        else:
            self.import_button.configure(text=tr('Intro. Juego'), command=self.inject,
                                         state=selected_state)
        self.results_menu.entryconfigure(0, state=selected_state)
        self.more_menu.entryconfigure(3, state=selected_state if not self.library_view
                                     and not self.steam_downloads_view else 'disabled')
        self.more_menu.entryconfigure(4, state=selected_state)
        self.toolbar.schedule_layout()
        self.schedule_reading_cells()
        self.update_inspector()

    def select_all(self):
        self.table.selection_set(self.table.get_children())
        self.update_status()

    def selected(self, items=None):
        indices = [int(i) for i in (self.table.selection() if items is None else items)]
        if not indices:
            raise ReplayError(tr('Selecciona una o varias repeticiones de la lista.'))
        if self.library_view:
            return self.library.entries([self.current[i][0]["sha256"] for i in indices])
        return [self.current[i] for i in indices]

    def ask_build(self, prompt, suggestion=''):
        value = simpledialog.askstring(tr('Versión del juego'), prompt,
                                       initialvalue=suggestion, parent=self.root)
        if value is None:
            return None
        value = value.strip()
        if not value or value.casefold() == UNKNOWN_GAME_BUILD:
            raise ReplayError(tr('Es necesario indicar la versión observada del juego.'))
        return value

    def require_build(self, *, destination=False):
        preference = self.settings_library.desktop_setting('game_build')
        if preference and preference['use_default']:
            return preference['version']
        if preference is None:
            prompt = tr('Indica la versión de VF5REVO WS. Se guardará como predeterminada.')
        elif destination:
            prompt = tr('Indica la versión de VF5REVO WS instalada en el destino.')
        else:
            prompt = tr('Indica la versión de origen de estas repeticiones.')
        version = self.ask_build(prompt, preference['version'] if preference else '')
        if version is not None and preference is None:
            self.settings_library.set_desktop_setting('game_build', dict(version=version, use_default=True))
        return version

    @action
    def add_build(self):
        version = self.ask_build(tr('Indica la nueva versión de VF5REVO WS.'))
        if version is None:
            return
        use_default = messagebox.askyesnocancel(tr('Versión predeterminada'), tr(
            '¿Quieres usar {version} como predeterminada a partir de ahora? '
            'Si eliges No, se preguntará la versión en cada operación.').format(version=version),
            parent=self.root)
        if use_default is not None:
            self.settings_library.set_desktop_setting('game_build', dict(version=version, use_default=use_default))

    @action
    def open_file(self):
        data_dir = default_library_path().parent
        filename = filedialog.askopenfilename(
            parent=self.root, title=tr('Abrir repeticiones'),
            initialdir=data_dir if data_dir.is_dir() else self.library.path.parent,
            filetypes=[(tr('Archivos de repeticiones'), '*.vf5wsbundle *.vf5wsr *.dat'),
                       (tr('Paquetes VF5'), '*.vf5wsbundle *.vf5wsr'),
                       (tr('Repeticiones del juego'), '*.dat')])
        if not filename:
            return
        path = Path(filename)
        if path.suffix.lower() == '.dat':
            self.load_dat(path)
        else:
            self.set_entries(read_collection(path), str(path), bundle_path=path)

    def load_dat(self, path):
        version = self.require_build()
        if version is not None:
            self.set_entries(entries_from_dat(path, version, allow_custom_name=True), str(path))

    @action
    def open_downloads(self):
        path = self.import_target(for_view=True)
        if path is not None:
            if not is_steam_downloads(path):
                raise ReplayError(tr('Selecciona el dl_replay.dat de la carpeta remote de la cuenta de Steam.'))
            self.load_dat(path)

    @action
    def import_initial_downloads(self):
        targets = discover_import_targets()
        title = tr('Almacén inicial')
        if not targets:
            if has_steam_game_manifest():
                notice = tr('Se encontró VF5REVO WS en Steam, pero no su archivo de repeticiones descargadas.')
            else:
                notice = tr('No se encontró VF5REVO WS en las ubicaciones de Steam detectadas.')
            messagebox.showinfo(title, notice + '\n\n' + tr(
                'Pulsa Abrir y selecciona un archivo de repeticiones para empezar a llenar el almacén.'),
                parent=self.root)
            self.settings_library.set_desktop_setting('initial_downloads_pending', False)
            self.require_build()
            return

        version = self.require_build()
        if version is None:
            return
        added = 0
        errors = []
        for target in targets:
            path = Path(target['path'])
            try:
                if path.stat().st_size == 0:
                    continue
                entries = entries_from_dat(path, version)
                added += self.library.save(entries, str(path))['added']
            except (ReplayError, OSError, sqlite3.Error) as exc:
                errors.append(f'{path}: {exc}')
        self.reload_library()
        self.settings_library.set_desktop_setting('initial_downloads_pending', False)
        notice = tr('Repeticiones de Descargadas añadidas al almacén: {count}.').format(count=added)
        if errors:
            messagebox.showwarning(title, notice + '\n\n' + tr(
                'No se pudieron leer o guardar estos archivos:') + '\n' + '\n'.join(errors),
                parent=self.root)
        else:
            messagebox.showinfo(title, notice, parent=self.root)

    @action
    def show_library(self):
        self.set_entries([(m, None) for m in self.library.list()], tr('Almacén local'), True)

    @action
    def save(self):
        if self.library_view:
            return
        result = self.library.save(self.selected(), self.source)
        messagebox.showinfo(tr('Guardadas'), tr('{value0} añadidas; {value1} ya estaban guardadas.').format(
            value0=result['added'], value1=result['existing']), parent=self.root)
        if result['reviews']['conflicts']:
            self.review_dialog(result['reviews'], can_apply=False)

    @action
    def export(self, *, as_dat=False):
        extension, label = ('.dat', tr('Repeticiones del juego')) if as_dat else (
            '.vf5wsbundle', tr('Selección VF5'))
        filename = filedialog.asksaveasfilename(parent=self.root, title=tr('Exportar selección para otro PC'),
            defaultextension=extension, filetypes=[(label, '*' + extension)], confirmoverwrite=False)
        if not filename:
            return
        if self.review_target is not None and not self.save_review():
            return
        entries = self.selected()
        path = Path(filename)
        csv_path = None
        if as_dat:
            if any(any(review_values(manifest.get('review')).values()) for manifest, _ in entries):
                choice = messagebox.askyesnocancel(tr('Resultados y Notas'),
                    tr('El archivo DAT no conserva los resultados ni las notas. '
                       '¿Quieres exportarlos también en un CSV para compartirlos?'), parent=self.root)
                if choice is None:
                    return
                if choice:
                    csv_path = path.with_name(path.stem + '.csv')
            write_dat(path, entries, csv_path=csv_path)
        else:
            write_collection(path, entries)
        summary = tr('{value0} repeticiones exportadas.').format(value0=len(entries))
        if csv_path is not None:
            summary += '\n' + tr('CSV exportado: {path}').format(path=csv_path)
        messagebox.showinfo(tr('Exportación completada'), summary, parent=self.root)

    @staticmethod
    def review_summary(report):
        return tr('Coincidencias: {matched}. Cambios de campo: {updated}. Conflictos: {conflicts}. '
                  'Sin coincidencia: {unmatched}. Coincidencias ambiguas: {ambiguous}.').format(
            matched=report['matched'], updated=report['updated_fields'], conflicts=len(report['conflicts']),
            unmatched=len(report['unmatched']), ambiguous=len(report['ambiguous']))

    @staticmethod
    def conflict_details(report):
        lines = [tr('{hash} · {field}: actual «{current}»; CSV «{incoming}»').format(
            hash=item['sha256'][:12], field=tr('Resultado') if item['field'] == 'resultado' else tr('Notas'),
            current=item['current'], incoming=item['incoming']) for item in report['conflicts']]
        return '\n'.join(lines)

    def review_dialog(self, report, *, can_apply=True):
        """Show all discrepancies in a scrollable view before choosing a policy."""
        dialog = tk.Toplevel(self.root)
        dialog.title(tr('Resultados y notas del CSV'))
        dialog.geometry('950x550')
        dialog.transient(self.root)
        ttk.Label(dialog, text=self.review_summary(report), wraplength=900, padding=10).pack(fill='x')
        explanation = (tr('Las celdas vacías conservan los valores existentes. Elige cómo importar los datos.')
                       if can_apply else tr('Se han conservado los valores existentes en conflicto.'))
        ttk.Label(dialog, text=explanation, padding=10, wraplength=900).pack(fill='x')
        body = ttk.Frame(dialog, padding=10)
        body.pack(fill='both', expand=True)
        text = tk.Text(body, wrap='word', height=20)
        scroll = ttk.Scrollbar(body, orient='vertical', command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        text.pack(fill='both', expand=True)
        details = [self.conflict_details(report)]
        for label, key in ((tr('Sin coincidencia'), 'unmatched'),
                           (tr('Coincidencia ambigua'), 'ambiguous')):
            details.extend(label + ': ' + digest for digest in report[key])
        text.insert('1.0', '\n\n'.join(part for part in details if part))
        text.configure(state='disabled')
        choice = []

        def finish(value):
            choice.append(value)
            dialog.destroy()

        buttons = ttk.Frame(dialog, padding=10)
        buttons.pack(fill='x')
        if can_apply:
            ttk.Button(buttons, text=tr('Importar sin sustituir datos existentes'),
                       command=lambda: finish(False)).pack(side='left', padx=4)
            if report['conflicts']:
                ttk.Button(buttons, text=tr('Importar y sustituir los datos en conflicto'),
                           command=lambda: finish(True)).pack(side='left', padx=4)
        ttk.Button(buttons, text=tr('Cancelar') if can_apply else tr('Cerrar'),
                   command=lambda: finish(None)).pack(side='right', padx=4)
        dialog.grab_set()
        self.root.wait_window(dialog)
        return choice[0] if choice else None

    @action
    def export_csv(self):
        entries = self.selected()
        path = filedialog.asksaveasfilename(parent=self.root, title=tr('Crear CSV de resultados'),
            defaultextension='.csv', filetypes=[(tr('CSV de resultados'), '*.csv')])
        if path:
            write_csv(Path(path), entries)
            messagebox.showinfo(tr('CSV creado'), tr('Rellena resultado en orden jugador1-jugador2 '
                '(por ejemplo 3-1) y escribe tus comentarios en notas. Conserva las columnas de identificación.'),
                parent=self.root)

    @action
    def import_csv(self):
        path = filedialog.askopenfilename(parent=self.root, title=tr('Importar datos de CSV'),
                                         filetypes=[(tr('CSV de resultados'), '*.csv')])
        if not path:
            return
        rows = load_csv(Path(path))
        report = self.library.import_reviews(rows, path, dry_run=True)
        overwrite = self.review_dialog(report)
        if overwrite is None:
            return
        result = self.library.import_reviews(rows, path, overwrite=overwrite)
        messagebox.showinfo(tr('Importación de CSV completada'), self.review_summary(result), parent=self.root)
        if self.library_view:
            self.reload_library([self.current[int(item)][0]['sha256'] for item in self.table.selection()])
        else:
            self.show_library()

    def choose_import_batch(self, count):
        dialog = tk.Toplevel(self.root, background=BACKGROUND)
        dialog.title(tr('Límite de Descargadas'))
        dialog.transient(self.root)
        ttk.Label(dialog, text=tr('Has seleccionado {count} repeticiones. Descargadas admite {limit} por vez.').format(
            count=count, limit=MAX_RECORDS), padding=12).pack(anchor='w')
        buttons = ttk.Frame(dialog, padding=(8, 0, 8, 8))
        buttons.pack()
        choice = None

        def choose(value):
            nonlocal choice
            choice = value
            dialog.destroy()

        ttk.Button(buttons, text=tr('Deseleccionaré {count}').format(count=count - MAX_RECORDS),
                   command=dialog.destroy).pack(side='left', padx=4)
        ttk.Button(buttons, text=tr('Introducir las 100 primeras y dejar el resto seleccionado'),
                   command=lambda: choose('import')).pack(side='left', padx=4)
        dialog.bind('<Escape>', lambda _: dialog.destroy())
        dialog.wait_visibility()
        dialog.grab_set()
        self.root.wait_window(dialog)
        return choice

    @action
    def inject(self):
        selected = set(self.table.selection())
        ordered = [item for item in self.table.get_children() if item in selected]
        batch = ordered[:MAX_RECORDS]
        remaining = ordered[MAX_RECORDS:]
        if remaining and self.choose_import_batch(len(ordered)) != 'import':
            return
        entries = self.selected(batch)
        build = self.require_build(destination=True)
        if build is None:
            return
        target = self.import_target()
        if target is None:
            return
        data_dir = default_library_path().parent
        archive_dir = data_dir / 'retiradas'
        preview = import_entries(entries, target, build, dry_run=True, archive_dir=archive_dir)
        removed_count = len(preview['removedSha256s'])
        notice = tr('Destino: {target}\nVersión declarada: {version}\n{before} → {after} repeticiones.').format(
            target=target, version=build, before=preview['previousCount'], after=preview['newCount'])
        if removed_count:
            notice += '\n' + tr('Se retirarán {count} repeticiones antiguas para hacer sitio.').format(
                count=removed_count)
        notice += '\n\n' + tr(
            'Confirma que VF5REVO WS está instalado en este PC, el juego está cerrado y Steam está cerrado '
            'o Steam Cloud pausado. Se actualizará el respaldo acumulativo en la carpeta de datos de la aplicación.')
        if not messagebox.askokcancel(tr('Confirmar incorporación'), notice, parent=self.root):
            return

        removed_records = []
        result = import_entries(entries, target, build, game_closed=True, archive_dir=archive_dir,
                                backup_dir=data_dir / 'respaldos-descargadas',
                                missing_records=self.library.missing_records,
                                expected_target_sha256=preview['previousSha256'],
                                cumulative_backup=True, removed_records=removed_records)
        if remaining:
            self.table.selection_set(remaining)
            self.table.see(remaining[0])
            self.update_status()
        notice = tr('{count} repeticiones añadidas a Descargadas.').format(count=len(entries))
        if result['backups']:
            notice += '\n\n' + tr('DAT de respaldo actualizados:') + '\n' + '\n'.join(result['backups'])
        if result.get('archives'):
            notice += '\n\n' + tr('DAT de retiradas actualizados:') + '\n' + '\n'.join(result['archives'])
        messagebox.showinfo(tr('Incorporación completada'), notice, parent=self.root)
        if removed_records:
            self.offer_removed_replays(removed_records, result['target'], build)

    def offer_removed_replays(self, removed_records, source, build):
        missing = list(dict.fromkeys(self.library.missing_records(removed_records)))
        if not missing:
            return
        if messagebox.askyesno(tr('Repeticiones retiradas'), tr(
                '¿Quieres añadir al almacén las {count} repeticiones retiradas que aún faltan?').format(
                    count=len(missing)), parent=self.root):
            entries = entries_from_data(b''.join(missing), DEFAULT_GAME.import_file, build)
            saved = self.library.save(entries, source)
            if self.library_view:
                self.reload_library()
            messagebox.showinfo(tr('Guardadas'), tr('{value0} añadidas; {value1} ya estaban guardadas.').format(
                value0=saved['added'], value1=saved['existing']), parent=self.root)

    def import_target(self, *, for_view=False):
        targets = discover_import_targets()
        if len(targets) == 1:
            return Path(targets[0]["path"])
        if not targets:
            messagebox.showinfo(tr('No se encontraron Descargadas'), (
                tr('No se encontró dl_replay.dat en las cuentas de Steam detectadas. Puedes localizarlo manualmente en la siguiente ventana. Si todavía no existe, descarga una repetición desde el juego primero.')), parent=self.root)
            path = filedialog.askopenfilename(parent=self.root, title=tr('Localizar dl_replay.dat manualmente'),
                                              filetypes=[(tr('Descargadas'), "dl_replay.dat")])
            return Path(path) if path else None
        dialog = tk.Toplevel(self.root)
        dialog.title(tr('Elegir cuenta de Steam') if for_view else tr('Elegir cuenta de Steam destino'))
        dialog.geometry("950x320")
        prompt = (tr('Elige qué cuenta de Steam quieres ver.') if for_view else
                  tr('Hay varias cuentas con Descargadas. Elige dónde añadir las repeticiones.'))
        ttk.Label(dialog, text=prompt,
                  padding=10).pack(fill="x")
        box = tk.Listbox(dialog, exportselection=False)
        box.pack(fill="both", expand=True, padx=10)
        for item in targets:
            box.insert("end", tr('Cuenta {value0} · {value1}').format(value0=item['accountId'], value1=item['path']))
        selected = []
        def choose():
            indices = box.curselection()
            if indices:
                selected.append(Path(targets[indices[0]]["path"]))
                dialog.destroy()
        ttk.Button(dialog, text=tr('Usar esta cuenta'), command=choose).pack(pady=10)
        dialog.transient(self.root)
        dialog.grab_set()
        self.root.wait_window(dialog)
        return selected[0] if selected else None

    @action
    def choose_library(self):
        path = filedialog.asksaveasfilename(parent=self.root, title=tr('Abrir o crear almacén SQLite'),
            defaultextension=".sqlite3", filetypes=[(tr('Almacén'), "*.sqlite3")], confirmoverwrite=False)
        if path:
            self.library = Library(Path(path))
            self.show_library()

    @action
    def backup(self):
        path = filedialog.asksaveasfilename(parent=self.root, title=tr('Crear copia transportable del almacén'),
            defaultextension=".sqlite3", filetypes=[(tr('Almacén'), "*.sqlite3")])
        if path:
            self.library.backup(Path(path))
            messagebox.showinfo(tr('Copia creada'), tr('Puedes abrir esta copia con Elegir almacén en otro PC.'), parent=self.root)


def launch(library_path: Path | None = None):
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        raise ReplayError(tr('No se pudo abrir la interfaz gráfica: {value0}').format(value0=exc)) from exc
    try:
        Application(root, library_path or default_library_path(), initialize_downloads=library_path is None)
        root.mainloop()
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass
