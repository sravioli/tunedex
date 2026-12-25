# Feature Specification: Setup screen on the page

**Feature Branch**: none (work goes straight to `main`)

**Created**: 2026-12-24

**Status**: Draft

**Input**: User description: "Setup screen on the page: the first start in the browser: library, source folders, slskd, keys,
helper programs and automatic import. Uses the checks of `groovedex setup` and `groovedex config` from 001."

## Background

Without a library in the settings, the page does not open. In a terminal, `groovedex` offers `groovedex setup`
instead. Started from a menu, it only ends with a message that nobody sees. Settings on the page can change
the folders and keys later, but it does not say which helper programs are missing, nor whether slskd answers.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Set the folders on the first start (Priority: P1)

A person starts groovedex for the first time without a terminal. The browser opens with the setup screen. They
enter the library folder and the folders where new music arrives, save, and are on the normal page.

**Why this priority**: Without a library nothing else on the page works. This alone makes a first start in
the browser possible.

**Independent Test**: Start the page without settings, enter a library and a source folder that holds an
album, save, and import that album, without a terminal and without a restart.

**Acceptance Scenarios**:

1. **Given** no library in the settings, **When** the person starts the page, **Then** it opens and shows the
   setup screen, whichever address of the page they open.
2. **Given** the setup screen, **When** they save a library and source folders that are right, **Then** the
   normal page follows without a restart: the Inbox if there are source folders, else the Library.
3. **Given** a folder that `groovedex config` refuses, **When** they save, **Then** the reason is on the
   screen, nothing is saved, and all that they typed is still there.
4. **Given** the setup screen, **When** they close the browser without saving, **Then** the settings are as before.
5. **Given** a library in the settings, or one named at the start, **When** the page starts, **Then** it opens as
   it does today, without the setup screen.

---

### User Story 2 - Connect the optional services (Priority: P2)

On the same screen the person enters the address and key of slskd, and the Genius token. They can check
whether slskd answers before they save.

**Why this priority**: Downloads and one source of lyrics need them, but the library works without.

**Independent Test**: With a stand-in for slskd, check a right key, a wrong key and an address where nothing
answers, and save in each case.

**Acceptance Scenarios**:

1. **Given** an address and a key, **When** the person presses "Check", **Then** the screen says that slskd
   answers, or why not.
2. **Given** a slskd that does not answer, **When** the person saves, **Then** the settings are saved all the same.
3. **Given** a key that is saved already, **When** the screen opens, **Then** it says that a key is set, and does
   not show it.
4. **Given** no key at all, **When** the person saves, **Then** the setup is complete.

---

### User Story 3 - See what is missing, and import automatically (Priority: P3)

The screen names each helper program that is not installed and what does not work without it. The person can
turn on the automatic import.

**Why this priority**: Both help later. Neither is needed to begin.

**Independent Test**: Open the screen with one helper program missing, install it, check again. Save with the
automatic import on, and look at its state.

**Acceptance Scenarios**:

1. **Given** a missing helper program, **When** the screen opens, **Then** it names the program and what does
   not work without it. The person can save all the same.
2. **Given** a program that was installed meanwhile, **When** the person loads the screen again, **Then** it is no
   longer in the list, and what they typed is not lost if they used "Check again".
3. **Given** no source folder, **When** the person saves with the automatic import on, **Then** nothing is saved, and
   the screen says that it needs a source folder.
4. **Given** an automatic import that cannot be started, **When** the person saves, **Then** the settings are
   saved, and the page says that the automatic import is not on and why.

### Edge Cases

- **The library folder does not exist yet**: allowed. The screen says that the first import makes it.
- **Some settings are there, but no library**: their values are filled in, and those not touched stay as they are.
- **The settings file cannot be read**: the page does not open and names the file and the error, as today.
- **A setting is not of the right kind, such as a number for a folder**: groovedex names the setting and the file, as today.
- **`groovedex ui` with `--source` or `--old`, but no library**: it ends with an error that names `--library`, as today. Who
  names folders in a terminal can name the library too.
- **The library is set in a terminal while the screen is open**: the page goes on to the normal view by itself, within 10 seconds while it can be seen.
- **Two windows show the screen**: the one that saves last wins, as in Settings.
- **The computer has no systemd**: the automatic import cannot be turned on, and the screen says why.
- **Plain `groovedex` in a terminal without a library**: it still offers the setup there. After "no" it opens the
  page with the setup screen, where today it ends with an error.
- **A page without a library runs already**: starting groovedex again opens it.
- **Something other than the setup is asked of the page before a library is set**: it is refused, and changes nothing.

## Requirements *(mandatory)*

### Functional Requirements

**Opening**

- **FR-001**: The page MUST open without a library in the settings, from `groovedex` and from `groovedex ui` without folders,
  with or without a terminal. It then shows only the setup screen, at every address of the page.
- **FR-002**: With a library in the settings or named at the start, the page MUST open as before.
- **FR-003**: Without a library, the page MUST refuse every task, search and change except those of the setup screen.

**The screen**

- **FR-004**: The screen MUST have the library, one or more source folders, the slskd address and key, the Genius
  token, and the automatic import. Only the library is required.
- **FR-005**: It MUST show the present values. Of a key it MUST show only whether it is set.
- **FR-006**: It MUST name each missing helper program and what does not work without it, from the same list as
  `groovedex setup`, and MUST be able to look again without losing what was typed.
- **FR-007**: It MUST be able to check whether slskd answers with the address and key on the screen. A key that is
  saved and not typed again counts. The check MUST give up when slskd says nothing for 10 seconds, and MUST NOT save anything.
- **FR-008**: The automatic import MUST need a source folder and systemd. Without systemd its switch MUST be off and
  disabled, with the reason next to it. Without a source folder, saving with the switch on MUST be refused with the reason.

**Saving**

- **FR-009**: Saving MUST use the same checks as `groovedex config` and give the same reasons. All settings are
  saved, or none.
- **FR-010**: If saving is refused, everything typed MUST stay on the screen. The reason MUST stay until it is closed, and
  MUST be announced to screen readers.
- **FR-011**: A missing helper program or a slskd that does not answer MUST NOT prevent saving.
- **FR-012**: Settings that the person did not change MUST stay as they are, comments in the file included.
- **FR-013**: Once a library is set, from the screen or in a terminal, the normal page MUST follow without a restart: the
  Inbox if there are source folders, else the Library. The queue and the repair of downloads MUST then work as after a normal start.
- **FR-014**: If the settings are saved but the automatic import cannot be switched, the page MUST say both.

**Safety**

- **FR-015**: Keys MUST NOT appear on the page, in logs, in error messages or among the arguments of a command.
- **FR-016**: The requests of the screen MUST be refused if they come from another site, like all others of the page.

### Key Entities

- **Settings**: the ones of `groovedex config`: library, source folders, slskd address and key, Genius token. No new ones.
- **Helper program**: its name, whether it is there, and what does not work without it.
- **Automatic import**: on or off, and whether this computer can have it.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: From no settings to the first imported album takes no terminal, no editor and no restart.
- **SC-002**: A person who knows their folders finishes the setup in under 2 minutes.
- **SC-003**: For the same values, the screen and `groovedex config` accept and refuse the same, with the same reason: all
  the wrong values in the tests of `config` that can be entered on the screen.
- **SC-004**: A setup that is refused or left halfway leaves the settings file unchanged, byte for byte.
- **SC-005**: The setup screen is there within 1 second of opening the page.
- **SC-006**: The whole screen can be used with the keyboard alone, and at a width of 360 pixels without scrolling sideways.

## Assumptions

- One person uses the page, on the computer where groovedex runs. Folders are typed as paths: a browser does not tell a
  page the path of a chosen folder.
- The settings of 001 (`old`, `keep`, `prefer`) stay in Settings. A first start does not need them.
- Settings stays the place for later changes. The setup screen appears only while no library is set.
- `groovedex setup` stays as it is.

## Out of Scope

- A folder browser on the page, and installing helper programs from it.
- Setting up slskd itself.
- An entry in the applications menu, a desktop window, and other platforms than Linux.
