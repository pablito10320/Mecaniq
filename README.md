
# Mecaniq

Mecaniq is a native 2D physics sandbox for Linux, inspired by Algodoo. Create mechanical systems, experiment with physics, and build interactive simulations without needing Wine.

## Features

- 2D rigid-body physics simulation
- Gears, including hollow/internal gears
- Motorized gears with adjustable speed, torque, and direction
- Hinges, pins, welds, and springs
- Chains that can connect to objects and form closed loops
- Circles, polygons, and drawing tools
- Object cutting and manipulation
- Custom materials and physical properties
- Adjustable simulation environments
- Scene saving and loading
- Undo and redo

## Screenshot

<img width="1920" height="1080" alt="Mecaniq screenshot" src="https://github.com/user-attachments/assets/09e746e1-36c0-4ab9-8eb5-0681c0705c3f" />

## Requirements

- Linux
- Python 3
- pygame-ce 2.5.8 or newer
- Pymunk 7.2 or newer

## Download

To get the latest version, open the repository's **Code** menu and select **Download ZIP**.

You can also clone the repository:

```bash
git clone https://github.com/pablito10320/Mecaniq.git
cd Mecaniq
```

## Installation

It is recommended to use a virtual environment:

```bash
python -m venv .venv
source .venv/bin/activate
```

Install the required dependencies:

```bash
python -m pip install -r requirements.txt
```

## Run

From the project directory, run:

```bash
python mecaniq.py
```

## Technology

- **Python** — application logic
- **pygame-ce** — window, interface, and rendering
- **Pymunk** — 2D physics simulation

## Project Status

This repository contains the current version of Mecaniq. The source code is distributed directly through the repository; use **Code → Download ZIP** to download it. No separate installer or prebuilt executable is currently provided.

## Contributing

Bug reports, suggestions, and contributions are welcome. Open an issue to report a problem or discuss an improvement, or submit a pull request.

## License

Mecaniq is free software distributed under the **GNU General Public License v3.0 or later (GPL-3.0-or-later)**.

You may use, study, modify, and redistribute the software under the terms of the license. See [LICENSE](LICENSE) for the full license text.
