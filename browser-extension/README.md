# TestFlow Workflow Observer (Chrome)

This Manifest V3 extension records a small, explicit browser interaction trace and saves it to your authenticated TestFlow workspace.

## Install locally

1. Open `chrome://extensions`.
2. Enable **Developer mode**.
3. Choose **Load unpacked** and select this `browser-extension` folder.
4. Pin **TestFlow Workflow Observer**.
5. Open a normal website tab on the same origin you want to observe.
6. Open the extension popup. Enter:
   - TestFlow API URL (default: `https://testflow-ai-live.onrender.com`; use `http://localhost:8000` for local development).
   - A workflow name.
   - Your TestFlow workspace API key.
7. Choose **Start observing this tab**, perform the routine, then choose **Stop and review**.

The extension uploads only after you stop observation. The workflow then appears in the TestFlow sidebar under **Learned workflows**.

## What it records

- Navigation events and URL paths.
- Clicks on buttons, links, and button-like controls.
- Non-sensitive form submit events.
- Short accessible labels and element roles.
- At most 100 events per recording.

It strips query strings and URL fragments. It does not read or store input values, typed text, page body text, passwords, or payment field values. It skips clicks and form submits in forms containing common password, email, telephone, or card fields. This is a conservative safeguard, not a guarantee that every website's custom payment widget can be detected. Do not record while entering credentials, personal data, or payment information.

## Privacy and control

- Observation starts only when you click **Start observing this tab**.
- It is limited to the starting site's origin and stops when you click **Stop and review**.
- Data stays in extension storage until it is saved; unsaved recordings remain on the device.
- The API key is stored in Chrome extension local storage for this browser profile. Use only on a device/profile you control and remove it from extension storage by uninstalling the extension or clearing its extension data.
- Review a workflow before using it. A recorded trace is a hint about a routine, not a trusted script.

## Current execution boundary

The workspace can launch a learned workflow as a QA verification run. That run is instructed to stop before publishing, sending, placing an order, paying, deleting data, or other irreversible actions. It does not yet provide a general-purpose unattended desktop agent or a secure payment/LinkedIn integration. For those tasks, TestFlow should prepare the action and require your explicit final review/approval rather than silently completing it.
