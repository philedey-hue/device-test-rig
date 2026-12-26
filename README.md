# device-test-rig

Opens a public web page on virtual devices and saves screenshots and console errors.

Devices: iPhone and iPad Safari (simulators), Safari on macOS, Chrome on Android (emulator). All run on GitHub's standard hosted runners. No physical devices.

**Everything here is public**, including run inputs, logs and screenshots. Use public, already-live pages only. Never put passwords, tokens or personal details in a run.

## Run a check

    gh workflow run check.yml -f url=https://example.com/ -f "taps=More information"
    gh run watch
    gh run download

Inputs: `url`, `taps` (link or button text separated by `|`, or `css=selector`), `wait` (seconds before each screenshot), `targets` (`all`, `apple`, `android`), `orientation` (`portrait`, `landscape`, or `both`: upright, then turned with the page still open; phones and tablets only).

## Read the results

One folder per device: `00-loaded.png`, one screenshot after each tap, a last `NN-landscape.png` with `both`, `console.txt`, `summary.txt` (OK or FAIL for each tap).

## Limits

Simulators and emulators draw with the host machine's graphics, so a fault tied to a real device's memory or graphics chip may not show. Mac Safari only reports errors raised after the page has loaded.
