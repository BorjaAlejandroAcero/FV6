"""Desktop palette shared by the browser and its dialogs."""
from tkinter import ttk

BACKGROUND = '#161d25'
PANEL = '#202a35'
SIDEBAR = '#111820'
TEXT = '#edf2f6'
MUTED = '#a8b6c4'
ACCENT = '#66dfdc'
BORDER = '#435361'
READING_COLORS = {'confirmed': '#79e2ab', 'proposed': '#ffd179', 'ambiguous': '#ffb0c3'}
ALTERNATE_ROW = '#1c2630'
SELECTED_ROW = '#235a64'


def apply_theme(root):
    style = ttk.Style(root)
    style.theme_use('clam')
    root.configure(background=BACKGROUND)
    style.configure('.', background=BACKGROUND, foreground=TEXT, font=('TkDefaultFont', 10))
    style.configure('TFrame', background=BACKGROUND)
    style.configure('Panel.TFrame', background=PANEL)
    style.configure('Sidebar.TFrame', background=SIDEBAR)
    style.configure('TLabel', background=BACKGROUND, foreground=TEXT)
    style.configure('Muted.TLabel', foreground=MUTED)
    style.configure('Small.Muted.TLabel', font=('TkDefaultFont', 9))
    style.configure('SearchHint.TLabel', background=PANEL, foreground=MUTED)
    for state, foreground in READING_COLORS.items():
        style.configure(f'{state}.SearchHint.TLabel', foreground=foreground)
    style.configure('Heading.TLabel', font=('TkDefaultFont', 22, 'bold'))
    style.configure('Title.TLabel', font=('TkDefaultFont', 13, 'bold'))
    style.configure('Sidebar.TLabel', background=SIDEBAR, foreground=MUTED)
    style.configure('TButton', padding=(10, 8), background=PANEL, foreground=TEXT,
                    bordercolor=BORDER, focuscolor=ACCENT)
    style.map('TButton', background=[('active', '#31434e'), ('pressed', '#355663')],
              foreground=[('disabled', '#75818c')])
    style.configure('Nav.TButton', anchor='w', padding=(12, 12), background=SIDEBAR)
    style.configure('Selected.Nav.TButton', background='#19545c', foreground=TEXT)
    style.configure('Accent.TButton', background=ACCENT, foreground='#102329',
                    font=('TkDefaultFont', 10, 'bold'))
    style.map('Accent.TButton', background=[('active', '#9bf0ec'), ('disabled', '#34434c')],
              foreground=[('disabled', '#75818c')])
    style.configure('Chip.TButton', padding=(7, 3), foreground=ACCENT)
    style.configure('TMenubutton', padding=(10, 8), background=PANEL, foreground=TEXT)
    style.configure('TEntry', fieldbackground=PANEL, foreground=TEXT, insertcolor=TEXT,
                    bordercolor=BORDER, padding=5)
    style.configure('Tall.TEntry', padding=(5, 14))
    style.map('Date.TEntry', fieldbackground=[('invalid', '#602d35')])
    style.configure('TSpinbox', fieldbackground=PANEL, foreground=TEXT, arrowcolor=TEXT,
                    background=PANEL, bordercolor=BORDER, insertcolor=TEXT)
    style.configure('TCombobox', fieldbackground=PANEL, background=PANEL, foreground=TEXT,
                    arrowcolor=TEXT, bordercolor=BORDER, padding=4)
    style.map('TCombobox', fieldbackground=[('readonly', PANEL)],
              foreground=[('readonly', TEXT)], selectbackground=[('readonly', PANEL)],
              selectforeground=[('readonly', TEXT)])
    style.configure('Treeview', background=BACKGROUND, fieldbackground=BACKGROUND,
                    foreground=TEXT, rowheight=25, bordercolor=BORDER)
    style.map('Treeview', background=[('selected', SELECTED_ROW)], foreground=[('selected', '#ffffff')])
    style.configure('Treeview.Heading', background=PANEL, foreground=TEXT, padding=(8, 8),
                    font=('TkDefaultFont', 10, 'bold'))
    style.map('Treeview.Heading', background=[('active', '#31434e')])
    style.configure('TNotebook', background=BACKGROUND, borderwidth=0)
    style.configure('TNotebook.Tab', background=PANEL, foreground=MUTED, padding=(16, 10))
    style.map('TNotebook.Tab', background=[('selected', BACKGROUND)], foreground=[('selected', ACCENT)])
    style.layout('Review.TNotebook.Tab', [])
    style.configure('Active.Tab.TButton', foreground=ACCENT)
    style.configure('TPanedwindow', background=BORDER)
    style.configure('Vertical.TScrollbar', background=PANEL, troughcolor=BACKGROUND, arrowcolor=MUTED)
    style.configure('Horizontal.TScrollbar', background=PANEL, troughcolor=BACKGROUND, arrowcolor=MUTED)
    root.option_add('*Text.background', PANEL)
    root.option_add('*Text.foreground', TEXT)
    root.option_add('*Text.insertBackground', TEXT)
    root.option_add('*Text.selectBackground', '#235a64')
    root.option_add('*Listbox.background', PANEL)
    root.option_add('*Listbox.foreground', TEXT)
    root.option_add('*TCombobox*Listbox.background', PANEL)
    root.option_add('*TCombobox*Listbox.foreground', TEXT)
    root.option_add('*Menu.background', PANEL)
    root.option_add('*Menu.foreground', TEXT)
    root.option_add('*Menu.activeBackground', '#235a64')
