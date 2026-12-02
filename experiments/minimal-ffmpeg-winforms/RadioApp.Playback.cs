namespace RadioGolha;

internal sealed partial class RadioApp
{
    private void OnVolumeChanged(object? sender, EventArgs e)
    {
        Volatile.Write(ref _level, _volume.Value);
        _volumeValueLabel.Text = $"{_volume.Value}%";
    }

    private void Play() => _ = ChangeStation(_urlBox.Text);

    private void Stop_() => _ = ChangeStation(null);

    private async Task ChangeStation(string? url)
    {
        var request = ++_request;
        if (_session is { } old)
        {
            old.Cancellation ??= old.Stop.CancelAsync();
            Publish("stopping");
            await old.Work;
            await FinishCancellation(old.Cancellation);
        }
        if (request != _request || (url is not null && _closing)) return;

        if (url is null)
        {
            Publish("stopped");
            global::Events.Log("ui-stopped");
            return;
        }

        string[] attempts;
        try { attempts = Endpoints.Attempts(url); }
        catch (ArgumentException)
        {
            Publish("invalid");
            global::Events.Log("ui-invalid-url");
            return;
        }
        if (!File.Exists(Decoder)) { Publish("missing-decoder"); return; }

        SelectStationForUrl(url);
        SaveUrl();
        var initialVolume = _volume.Value / 100f;
        Publish("opening");
        var session = new PlaybackSession();
        _session = session;
        var work = Task.Run(() =>
        {
            try
            {
                var rendered = Playback.Run(Decoder, attempts, Timeout.InfiniteTimeSpan, initialVolume,
                    session.Stop.Token, () => Volatile.Read(ref _level) / 100f,
                    (state, percent, listening) => Volatile.Write(ref session.Status, new(state, percent, listening)));
                return rendered ? "stopped" : "failed";
            }
            catch (Exception ex)
            {
                global::Events.Log("ui-playback-failed", new { error = ex.GetType().Name, ex.HResult });
                return "failed";
            }
        });
        session.Work = work;
        var result = await work;
        if (ReferenceEquals(_session, session)) _session = null;
        if (session.Cancellation is { } cancellation) await FinishCancellation(cancellation);
        session.Stop.Dispose();
        if (request == _request) Publish(result);
    }

    private static async Task FinishCancellation(Task cancellation)
    {
        try { await cancellation; }
        catch (Exception ex) { System.Diagnostics.Debug.WriteLine(ex.GetType().Name); }
    }

    private void Publish(string state)
    {
        _playbackStatus = new(state, -1, 0);
        RenderStatus();
    }

    private void RenderStatus()
    {
        var status = _session is { Cancellation: null } session
            ? Volatile.Read(ref session.Status) : _playbackStatus;
        var (text, color) = status.State switch
        {
            "opening" => ("Connecting…", SystemColors.ControlText),
            "buffering" => (status.Buffer >= 0 ? $"Buffering: {status.Buffer}%" : "Buffering…", SystemColors.ControlText),
            "playing" => ("Playing", StatusPlaying),
            "reconnecting" => ("Reconnecting…", SystemColors.ControlText),
            "stopping" => ("Stopping…", SystemColors.ControlText),
            "stopped" => ("Stopped", SystemColors.ControlText),
            "invalid" => ("Enter a supported radio stream URL.", StatusError),
            "missing-decoder" => ("ffmpeg.exe was not found next to the app.", StatusError),
            "failed" => ("Playback failed. Check the stream and Windows audio output.", StatusError),
            _ => ("Ready", SystemColors.ControlText),
        };
        SetStatus(text, color);
        var marquee = status.State is "opening" or "reconnecting" || (status.State == "buffering" && status.Buffer < 0);
        var style = marquee ? ProgressBarStyle.Marquee : ProgressBarStyle.Continuous;
        if (_progress.Style != style) _progress.Style = style;
        _progress.Value = status.State == "playing" ? 100 : Math.Clamp(status.Buffer, 0, 100);
        var listening = Math.Max(0, status.ListeningMs / 1000);
        _progress.Text = status.State == "playing"
            ? $"{listening / 3600:D2}:{listening / 60 % 60:D2}:{listening % 60:D2}"
            : text;
    }

    protected override void OnShown(EventArgs e)
    {
        base.OnShown(e);
        if (_autoPlayStartupItem.Checked) Play();
    }

    protected override async void OnFormClosing(FormClosingEventArgs e)
    {
        base.OnFormClosing(e);
        if (e.Cancel || _closeReady) return;
        if (_session is null && !_closing)
        {
            SaveUrl();
            return;
        }
        e.Cancel = true;
        if (_closing) return;
        _closing = true;
        Enabled = false;
        await ChangeStation(null);
        SaveUrl();
        _closeReady = true;
        BeginInvoke(Close);
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            _pollTimer.Dispose();
            _toolTip.Dispose();
        }
        base.Dispose(disposing);
    }
}
