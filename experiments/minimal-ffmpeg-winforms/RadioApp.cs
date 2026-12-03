using System.Text;
namespace RadioGolha;

/// <summary>
/// Production WinForms layout and station commands, with experimental playback.
/// </summary>
internal sealed partial class RadioApp : Form
{
    // ---------------- constants ----------------
    private const string AppTitle = "Radio Golha — FFmpeg experiment";
    private const string DefaultUrl = "mms://www.radiogolha.net/RadioGolha";

    private static readonly string UrlFile = Profile.FileFor(".radio_golha_url");
    private static readonly string SettingsFile = Profile.FileFor(".radio_golha_settings.json");
    private static readonly string Decoder = Path.Combine(AppContext.BaseDirectory, "ffmpeg.exe");

    private static readonly Color StatusPlaying = Color.FromArgb(0x1B, 0x7F, 0x3B);
    private static readonly Color StatusError = Color.FromArgb(0xC0, 0x39, 0x2B);

    // ---------------- UI controls ----------------
    private readonly System.Windows.Forms.Timer _pollTimer = new() { Interval = 500 };
    private readonly ToolTip _toolTip = new();
    private TextBox _urlBox = null!;
    private TrackBar _volume = null!;
    private Label _volumeValueLabel = null!;
    private ComboBox _stationCombo = null!;
    private Button _favoriteButton = null!;
    private ToolStripMenuItem _favoritesOnlyItem = null!;
    private ToolStripMenuItem _autoPlaySelectItem = null!;
    private ToolStripMenuItem _autoPlayStartupItem = null!;
    private List<RadioStation> _stations = new();
    private bool _updatingStationUi;

    private Button _playButton = null!;
    private Button _stopButton = null!;
    private TextProgressBar _progress = null!;
    private ToolStripStatusLabel _statusItem = null!;

    private sealed record PlaybackStatus(string State, int Buffer, long ListeningMs);
    private PlaybackStatus _playbackStatus = new("ready", -1, 0);
    private sealed class PlaybackSession
    {
        public CancellationTokenSource Stop { get; } = new();
        public Task Work { get; set; } = Task.CompletedTask;
        public Task? Cancellation { get; set; }
        public PlaybackStatus Status = new("opening", -1, 0);
    }

    private PlaybackSession? _session;
    private int _request;
    private int _level = 80;
    private bool _closing, _closeReady;

    public RadioApp()
    {
        BuildUi();
        _pollTimer.Tick += (_, _) => RenderStatus();
        _pollTimer.Start();
    }

    // ---------------- build the UI ----------------
    private void BuildUi()
    {
        Text = AppTitle;
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        AutoScaleMode = AutoScaleMode.Font;
        AutoScaleDimensions = new SizeF(7F, 15F);
        Font = new Font("Segoe UI", 9F);
        Icon = SystemIcons.Application;

        var root = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            ColumnCount = 1,
            Padding = new Padding(16),
            BackColor = SystemColors.Control,
        };
        root.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100F));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));

        // --- station picker row ---
        var stationRow = new TableLayoutPanel
        {
            Dock = DockStyle.Top,
            AutoSize = true,
            ColumnCount = 3,
            Margin = new Padding(0, 0, 0, 12),
            Padding = new Padding(0),
        };
        stationRow.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        stationRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100F));
        stationRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 40F));
        var stationLabel = new Label
        {
            Text = "Station:",
            AutoSize = true,
            Anchor = AnchorStyles.Left,
            Margin = new Padding(0, 6, 8, 0),
        };
        stationRow.Controls.Add(stationLabel, 0, 0);
        _stationCombo = new ComboBox
        {
            DropDownStyle = ComboBoxStyle.DropDownList,
            Dock = DockStyle.Fill,
            MaxDropDownItems = 14,
            AccessibleName = "Station",
            TabIndex = 0,
            Margin = new Padding(0, 2, 8, 2),
            Font = new Font("Segoe UI", 9F),
        };
        _stationCombo.SelectedIndexChanged += (_, _) => OnStationSelected();
        stationRow.Controls.Add(_stationCombo, 1, 0);
        _favoriteButton = new Button
        {
            Text = "☆",
            Dock = DockStyle.Fill,
            TabIndex = 1,
            Margin = new Padding(0, 2, 0, 2),
            Font = new Font("Segoe UI", 12F),
            FlatStyle = FlatStyle.Standard,
        };
        _favoriteButton.Click += (_, _) => ToggleFavorite();
        stationRow.Controls.Add(_favoriteButton, 2, 0);
        root.Controls.Add(stationRow, 0, 0);

        // --- stream URL row ---
        var urlRow = new TableLayoutPanel
        {
            Dock = DockStyle.Top,
            AutoSize = true,
            ColumnCount = 2,
            Margin = new Padding(0, 0, 0, 12),
            Padding = new Padding(0),
        };
        urlRow.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        urlRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100F));
        var urlLabel = new Label
        {
            Text = "Stream URL:",
            AutoSize = true,
            Anchor = AnchorStyles.Left,
            Margin = new Padding(0, 6, 8, 0),
        };
        urlRow.Controls.Add(urlLabel, 0, 0);
        _urlBox = new TextBox
        {
            Dock = DockStyle.Fill,
            Text = LoadUrl() ?? DefaultUrl,
            AccessibleName = "Stream URL",
            TabIndex = 2,
            Margin = new Padding(0, 2, 0, 2),
            Font = new Font("Segoe UI", 9F),
        };
        _urlBox.KeyDown += (_, e) =>
        {
            if (e.KeyCode != Keys.Enter) return;
            e.SuppressKeyPress = true;
            Play();
        };
        urlRow.Controls.Add(_urlBox, 1, 0);
        root.Controls.Add(urlRow, 0, 1);

        // --- volume row ---
        var volumeRow = new TableLayoutPanel
        {
            Dock = DockStyle.Top,
            AutoSize = true,
            ColumnCount = 3,
            Margin = new Padding(0, 0, 0, 12),
            Padding = new Padding(0),
        };
        volumeRow.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        volumeRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100F));
        volumeRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 45F));
        var volumeLabel = new Label
        {
            Text = "Volume:",
            AutoSize = true,
            Anchor = AnchorStyles.Left,
            Margin = new Padding(0, 6, 8, 0),
        };
        volumeRow.Controls.Add(volumeLabel, 0, 0);
        _volume = new TrackBar
        {
            Minimum = 0,
            Maximum = 100,
            Value = 80,
            TickStyle = TickStyle.None,
            SmallChange = 1,
            LargeChange = 10,
            AutoSize = false,
            Height = 30,
            Dock = DockStyle.Fill,
            AccessibleName = "Volume",
            TabIndex = 3,
            Margin = new Padding(0),
        };
        _volume.ValueChanged += OnVolumeChanged;
        volumeRow.Controls.Add(_volume, 1, 0);
        _volumeValueLabel = new Label
        {
            Text = "80%",
            AutoSize = false,
            Dock = DockStyle.Fill,
            TextAlign = ContentAlignment.MiddleRight,
            Margin = new Padding(4, 6, 0, 0),
            Font = new Font("Segoe UI", 9F, FontStyle.Bold),
        };
        volumeRow.Controls.Add(_volumeValueLabel, 2, 0);
        root.Controls.Add(volumeRow, 0, 2);

        // --- buttons row ---
        var buttonRow = new TableLayoutPanel
        {
            Dock = DockStyle.Top,
            AutoSize = true,
            ColumnCount = 2,
            Margin = new Padding(0, 0, 0, 12),
            Padding = new Padding(0),
        };
        buttonRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50F));
        buttonRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50F));
        buttonRow.RowStyles.Add(new RowStyle(SizeType.Absolute, 36F));
        _playButton = new Button
        {
            Text = "Play",
            Dock = DockStyle.Fill,
            TabIndex = 4,
            Margin = new Padding(0, 0, 4, 0),
            Font = new Font("Segoe UI", 9F),
        };
        _stopButton = new Button
        {
            Text = "Stop",
            Dock = DockStyle.Fill,
            TabIndex = 5,
            Margin = new Padding(4, 0, 4, 0),
            Font = new Font("Segoe UI", 9F),
        };
        buttonRow.Controls.Add(_playButton, 0, 0);
        buttonRow.Controls.Add(_stopButton, 1, 0);
        _playButton.Click += (_, _) => Play();
        _stopButton.Click += (_, _) => Stop_();
        root.Controls.Add(buttonRow, 0, 3);

        // --- progress bar ---
        _progress = new TextProgressBar
        {
            Minimum = 0,
            Maximum = 100,
            Value = 0,
            Style = ProgressBarStyle.Continuous,
            Dock = DockStyle.Top,
            Height = 22,
            Margin = new Padding(0, 0, 0, 8),
            Font = new Font("Segoe UI", 9F, FontStyle.Bold),
        };
        root.Controls.Add(_progress, 0, 4);

        // --- status bar ---
        _statusItem = new ToolStripStatusLabel("Ready")
        {
            Spring = true,
            TextAlign = ContentAlignment.MiddleLeft,
            Font = new Font("Segoe UI", 9F),
        };
        var statusStrip = new StatusStrip
        {
            SizingGrip = false,
            BackColor = SystemColors.Control,
        };
        statusStrip.Items.Add(_statusItem);

        var menu = BuildMenu();

        Controls.Add(root);
        Controls.Add(menu);
        Controls.Add(statusStrip);


        Profile.ImportProductionFiles();
        LoadSettings();
        LoadStations();

        // size the window to fit content
        var wanted = root.GetPreferredSize(new Size(448, 0));
        ClientSize = new Size(448, wanted.Height + menu.Height + statusStrip.Height);

        // disable built-in playback if VLC/library is unavailable
    }
    // ---------------- save/load last URL ----------------
    private static string? LoadUrl()
    {
        try
        {
            var value = File.ReadAllText(UrlFile, Encoding.UTF8).Trim();
            return value.Length == 0 ? null : value;
        }
        catch
        {
            return null;
        }
    }

    private void SaveUrl()
    {
        try
        {
            File.WriteAllText(UrlFile, _urlBox.Text.Trim(), new UTF8Encoding(false));
        }
        catch
        {
            // best effort - ignoring is fine, exactly like the Python version
        }
    }

    // ---------------- settings (auto-play, ...) ----------------
    private void LoadSettings()
    {
        try
        {
            if (!File.Exists(SettingsFile))
                return;

            using var document = System.Text.Json.JsonDocument.Parse(File.ReadAllText(SettingsFile, Encoding.UTF8));
            var root = document.RootElement;
            if (root.TryGetProperty("AutoPlayOnSelect", out var select) && select.ValueKind == System.Text.Json.JsonValueKind.True)
                _autoPlaySelectItem.Checked = true;
            if (root.TryGetProperty("AutoPlayOnStartup", out var startup) && startup.ValueKind == System.Text.Json.JsonValueKind.True)
                _autoPlayStartupItem.Checked = true;
        }
        catch
        {
            // ignore malformed settings
        }
    }

    private void SaveSettings()
    {
        try
        {
            var json = $"{{ \"AutoPlayOnSelect\": {_autoPlaySelectItem.Checked.ToString().ToLowerInvariant()}, \"AutoPlayOnStartup\": {_autoPlayStartupItem.Checked.ToString().ToLowerInvariant()} }}";
            File.WriteAllText(SettingsFile, json, new UTF8Encoding(false));
        }
        catch
        {
            // best effort
        }
    }

    // ---------------- station list ----------------
    /// <summary>Menu with the station-list commands (add, import, remove, favorites).</summary>
    private MenuStrip BuildMenu()
    {
        var addItem = new ToolStripMenuItem("&Add station...", null, (_, _) => AddStation())
        {
            ShortcutKeys = Keys.Control | Keys.N,
        };
        var importItem = new ToolStripMenuItem("&Import stations...", null, (_, _) => ImportStations())
        {
            ShortcutKeys = Keys.Control | Keys.I,
        };
        var removeItem = new ToolStripMenuItem("&Remove station", null, (_, _) => RemoveStation());

        _favoritesOnlyItem = new ToolStripMenuItem("Show &favorites only", null, (_, _) => RefreshStationList())
        {
            CheckOnClick = true,
        };

        _autoPlaySelectItem = new ToolStripMenuItem("Auto-play on &select", null, (_, _) => SaveSettings())
        {
            CheckOnClick = true,
        };
        _autoPlayStartupItem = new ToolStripMenuItem("Auto-play on &startup", null, (_, _) => SaveSettings())
        {
            CheckOnClick = true,
        };

        var stationsMenu = new ToolStripMenuItem("&Stations");
        stationsMenu.DropDownItems.AddRange(new ToolStripItem[]
        {
            addItem,
            importItem,
            removeItem,
            new ToolStripSeparator(),
            _favoritesOnlyItem,
            new ToolStripSeparator(),
            _autoPlaySelectItem,
            _autoPlayStartupItem,
        });

        var menu = new MenuStrip();
        menu.Items.Add(stationsMenu);
        return menu;
    }

    /// <summary>Fill the station combo from the saved list (seeded from radios.json).</summary>
    private void LoadStations()
    {
        _stations = StationStore.Load();
        RefreshStationList();
        SelectStationForUrl(_urlBox.Text.Trim());
    }

    private RadioStation? SelectedStation => _stationCombo.SelectedItem as RadioStation;

    /// <summary>
    /// Rebuild the combo: favorites first (with a star), or only favorites when
    /// the "Show favorites only" menu item is checked.
    /// </summary>
    private void RefreshStationList()
    {
        var wanted = SelectedStation?.Url ?? _urlBox.Text.Trim();

        _updatingStationUi = true;
        try
        {
            _stationCombo.BeginUpdate();
            _stationCombo.Items.Clear();

            var visible = _favoritesOnlyItem.Checked
                ? _stations.Where(station => station.Favorite)
                : _stations;

            foreach (var station in visible.OrderByDescending(station => station.Favorite))
                _stationCombo.Items.Add(station);

            _stationCombo.EndUpdate();
        }
        finally
        {
            _updatingStationUi = false;
        }

        SelectStationForUrl(wanted);
    }

    private void SelectStationForUrl(string url)
    {
        _updatingStationUi = true;
        try
        {
            var index = -1;
            for (var i = 0; i < _stationCombo.Items.Count; i++)
            {
                if (_stationCombo.Items[i] is RadioStation station
                    && string.Equals(station.Url, url, StringComparison.OrdinalIgnoreCase))
                {
                    index = i;
                    break;
                }
            }

            _stationCombo.SelectedIndex = index;
        }
        finally
        {
            _updatingStationUi = false;
        }

        UpdateFavoriteButton();
    }

    private void OnStationSelected()
    {
        if (_updatingStationUi)
            return;

        if (SelectedStation is { } station)
            _urlBox.Text = station.Url;

        UpdateFavoriteButton();

        if (!_updatingStationUi && _autoPlaySelectItem.Checked && SelectedStation is not null)
            Play();
    }

    private void UpdateFavoriteButton()
    {
        var station = SelectedStation;
        _favoriteButton.Enabled = station is not null;
        _favoriteButton.Text = station?.Favorite == true ? "★" : "☆";
        var action = station?.Favorite == true ? "Remove from favorites" : "Add to favorites";
        _favoriteButton.AccessibleName = action;
        _toolTip.SetToolTip(_favoriteButton, action);
    }

    private void ToggleFavorite()
    {
        if (SelectedStation is not { } station)
            return;

        station.Favorite = !station.Favorite;
        StationStore.Save(_stations);
        RefreshStationList();
    }

    /// <summary>Ask for a name + URL and append the station to the list.</summary>
    private void AddStation()
    {
        using var dialog = new StationDialog(string.Empty, _urlBox.Text.Trim());
        if (dialog.ShowDialog(this) != DialogResult.OK)
            return;

        var url = dialog.StationUrl;
        var existing = _stations.FirstOrDefault(
            station => string.Equals(station.Url, url, StringComparison.OrdinalIgnoreCase));

        if (existing is not null)
        {
            SelectStationForUrl(existing.Url);
            MessageBox.Show(this, "That stream is already in the station list.", AppTitle,
                MessageBoxButtons.OK, MessageBoxIcon.Information);
            return;
        }

        var added = new RadioStation { Name = dialog.StationName, Url = url };
        _stations.Add(added);
        StationStore.Save(_stations);
        RefreshStationList();
        SelectStationForUrl(added.Url);
        _urlBox.Text = added.Url;
    }

    /// <summary>Merge a station list from a JSON file into the current list.</summary>
    private void ImportStations()
    {
        using var dialog = new OpenFileDialog
        {
            Title = "Import stations",
            Filter = "Station lists (*.json)|*.json|All files (*.*)|*.*",
            CheckFileExists = true,
        };
        if (dialog.ShowDialog(this) != DialogResult.OK)
            return;

        List<RadioStation> imported;
        try
        {
            imported = StationStore.Parse(File.ReadAllText(dialog.FileName, Encoding.UTF8));
        }
        catch (Exception err)
        {
            MessageBox.Show(this, $"Could not read that file:\n{err.Message}", AppTitle,
                MessageBoxButtons.OK, MessageBoxIcon.Error);
            return;
        }

        if (imported.Count == 0)
        {
            MessageBox.Show(this, "No stations were found in that file.", AppTitle,
                MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }

        var count = StationStore.Merge(_stations, imported);
        if (count > 0)
            StationStore.Save(_stations);

        RefreshStationList();
        MessageBox.Show(
            this,
            count == 0
                ? "All stations in that file are already in the list."
                : $"Imported {count} station(s).",
            AppTitle, MessageBoxButtons.OK, MessageBoxIcon.Information);
    }

    private void RemoveStation()
    {
        if (SelectedStation is not { } station)
            return;

        var answer = MessageBox.Show(this, $"Remove \"{station.Name}\" from the list?", AppTitle,
            MessageBoxButtons.YesNo, MessageBoxIcon.Question);
        if (answer != DialogResult.Yes)
            return;

        _stations.Remove(station);
        StationStore.Save(_stations);
        RefreshStationList();
    }

    // ---------------- actions ----------------
    private void SetStatus(string text, Color color)
    {
        _statusItem.Text = text;
        _statusItem.ForeColor = color;
    }

}
