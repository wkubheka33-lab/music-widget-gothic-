# music-widget-gothic-
Thought it was cool so  made a widget for spotify for windows laptops 
# Now Playing: a gothic Spotify desktop widget

A small desktop widget for Windows that shows the song you're currently playing on Spotify, with a cybersigilism / neotribal gothic look. The colours adapt to each album cover.

<!-- Add a screenshot of the widget as screenshot.png in this folder, or delete this line -->
![Screenshot](screenshot.png)

## Features

- Shows title, artist, album art, progress and time
- Play/pause, next and previous buttons
- Accent colours pulled from the album cover (greyscale covers go silver)
- Borderless, see-through, draggable, and kept behind your other windows
- Hides itself when Spotify isn't running and reappears when it is
- No Spotify API, no login, and no Premium needed

## How it works

Instead of the Spotify Web API (which now requires Premium for developer apps), the widget reads the Windows media session, the same data behind the media panel in the volume flyout. The Spotify desktop app publishes its current track there, and the buttons send play/pause/skip commands back to it through the same interface.

## Requirements

- Windows 10 or 11
- Python 3.10 or newer (developed on 3.14)
- The **Spotify desktop app** (not the web player)

## Install

```bash
git clone https://github.com/wkubheka33-lab/music-widget-gothic-.git
cd music-widget-gothic-
pip install -r requirements.txt
```

## Run

```bash
python nowplaying.py
```

The widget starts hidden and appears once Spotify is open and playing something.

To run it without a console window, rename the file to `nowplaying.pyw` and double-click it. To start it with Windows, press `Win+R`, type `shell:startup`, and put a shortcut to it in that folder.

Close it with the dagger in the top-right corner, or end `pythonw.exe` in Task Manager when Spotify is closed and the widget is hidden.

## Customising

Everything is in `nowplaying.py`:

| What | Where |
|------|-------|
| Pattern of the grit and specks | `SEED` |
| Widget size and layout | `W, H` and the layout constants (coordinates are hand-placed, so resizing means adjusting them) |
| Fonts | the `pick(...)` calls in `Widget.__init__` |
| Default colour (before a cover loads) | `DEFAULT_PAL` |
| How much of the title/artist shows before it's cut off | the `shorten(...)` calls in `refresh` |

For the title font I used [Cinzel](https://fonts.google.com/specimen/Cinzel) (free, SIL Open Font License). It's optional: the widget falls back to Palatino or Georgia if it isn't installed. Fonts aren't bundled in this repo.

## Limitations

- Windows only, because it uses the Windows media session API
- Works with the Spotify desktop app; other players would need the app filter in `get_session()` changed
- The progress position is estimated between updates, so it can drift slightly
- Windows may hide the widget when you use "Show desktop"

## License

Add a license of your choice (MIT is a common pick for small projects).
