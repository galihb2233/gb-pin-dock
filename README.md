# PinDock 📌

A sleek, lightweight floating dock widget for Windows designed for power users who work with many folders and shortcuts.

## Key Features

1. **Drag-and-Drop Pinning**:
   - Drag and drop any folder directly from Windows Explorer or your desktop onto PinDock to pin it immediately.
   - Pinned folders display their genuine high-resolution system icon and folder name below the icon.

2. **Native Windows Explorer Smart Switching (No Duplicate Windows)**:
   - When you click a pinned folder, PinDock checks all currently opened Windows Explorer windows and tabs.
   - If an open Explorer window already has that folder open, PinDock brings it straight to the foreground and focuses it.
   - No unnecessary duplicate Explorer windows cluttering your taskbar!
   - If the folder isn't open yet, it opens it cleanly. You can also configure it to navigate the active Explorer window if desired.

3. **Desktop Shortcuts (.lnk) with Full Native Icons Intact**:
   - Drag and drop desktop shortcuts (`.lnk` files) or application shortcuts onto PinDock.
   - Preserves genuine high-resolution icons (up to 256x256) and clean application names.
   - If a shortcut points to a folder, it uses smart Explorer window focusing; if it points to an app or file, it launches/activates it.

4. **Multi-Window Support ("New Pin Windows")**:
   - Create and maintain multiple independent floating pin docks (e.g., "Work Folders", "Assets", "Marvel Projects", "Tools").
   - Click `➕` in the dock header or right-click to open a new pin window anytime.
   - Each dock remembers its own position, items, orientation, and always-on-top preference.

5. **Dynamic Expansion & Layout Modes**:
   - **Horizontal Mode**: Expands dynamically in width as you add more folders, keeping a compact height.
   - **Vertical Mode**: Expands dynamically in height as you add more folders, keeping a compact width.
   - Switch layout modes on the fly with a single click of the `↔` / `↕` button.

6. **Always on Top (Switchable)**:
   - Toggle floating pin mode on or off via the `📌` button in the header or the context menu.
   - Active pin glows with a highlighted accent indicator.

7. **Draggable & Resizable**:
   - Click and drag the header or empty space to position the dock anywhere on your screens.
   - Drag any edge or corner to manually resize the dock.
   - If resized smaller than the items, smooth scrollbars and mouse-wheel scrolling let you browse all pins seamlessly.
   - Double-click the dock title or click "Auto-Fit Size" in the menu to automatically snap the window back to optimal size.

8. **System Tray Integration**:
   - Runs quietly in the Windows system tray with a menu to create new pin windows, show/hide all docks, toggle settings, or exit.

---

## How to Run

- **Direct Launch**: Double-click `Launch_PinDock.bat` or the `PinDock.lnk` shortcut on your Desktop.
- **Python**: `pythonw main.py` or `python main.py`
- **Standalone Exe**: Located in `dist\PinDock.exe` (no Python needed).

---

## Controls & Context Menu

- **Left-Click Item**: Focuses the folder in Windows Explorer (or launches the shortcut).
- **Right-Click Item**:
  - *Focus Open Window / Open*
  - *Open in New Explorer Window* (forces a separate window)
  - *Open in Terminal / PowerShell*
  - *Copy Path*
  - *Rename Pin...*
  - *Unpin from Dock*
- **Header Buttons**:
  - `↔` / `↕`: Toggle Horizontal / Vertical dock layout
  - `📌`: Toggle Always on Top
  - `➕`: Create a new Pin Window
  - `⋮`: Dock options menu
  - `✕`: Close this dock (prompts if it contains items)
- **Double-Click Title**: Rename the dock inline.
