# Frontend mockup

These are the 21 screens of the Arachne mockup, one file per screen. Each screen uses sample data and does not call the coordinator.

## Open it

The [delivery roadmap](../roadmap.md#which-milestone-delivers-each-screen) links every screen and says which milestone builds it.

Open `index.html` in a browser to see every screen on one page, or open a single screen such as `Review.dc.html`. Links between screens work, and nothing loads from the network.

If your browser blocks local fonts, serve the folder and open `http://127.0.0.1:8090`:

```sh
python -m http.server 8090 --bind 127.0.0.1 --directory docs/mockups
```

`phone-companion.pdf` shows the phone screens. It is older than the other screens: it still shows the old task count, a cost estimate, and a preselected answer.

## Change it

Git keeps the versions, so file names never carry a version number. Edit the screen in place, and add a line to the table below in the same pull request.

| To change | Edit |
| --- | --- |
| One screen | Its `.dc.html` file |
| The sidebar on every screen | `assets/Nav.js` |
| Colors, mats, and print texture | `assets/arachne.css` |
| Fonts | `assets/fonts.css` |
| What a change affects on the code map | `assets/impact.js` |

`assets/dc-runtime.js` and the React files are generated or third-party code. Leave them as they are. Keep `assets/FONT-LICENSES.txt` with the fonts.

## Versions

| Version | Date | What changed |
| --- | --- | --- |
| 2.2 | 18 December 2026 | **Ready to merge** has a **What this affects** panel. **Code map** shows what a change to any file could reach. |
| 2.1 | 17 December 2026 | **Ready to merge** shows the caps used by the run beside the acceptance checks. |
| 2 | 17 December 2026 | Riso print look and new logos. Decisions have no preselected answer. The screens match the product spec. |
| 1 | 14 December 2026 | First upload, in commit `5a7d0c6`. Replaced by version 2. |

To get version 1 back, including its mat color PDF, restore its files from that commit:

```sh
git restore --source=5a7d0c6 -- "Agent SDLC frontend mockup*"
```
