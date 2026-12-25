# Research

1. **Results in memory, not in a file.** The person can run the task again, and a saved result would be about an older library. The duplicate albums do the same. A file would be new stored data to migrate.
2. **The callback gets the record, not only the data.** `check` ends with code 1 when it finds a problem, and that is when its warnings matter most. A stopped import has added albums too. But a failed search for duplicates has an empty list, which must not become "No duplicate albums". So the caller looks at the outcome.
3. **Warnings by album.** "No synced lyrics" can concern thousands of songs. One row for each album with the number of songs stays readable.
4. **Two warnings are left out of the list**: suspect sound and albums with missing songs are under "Needs attention", with their actions.
5. **Imports of the page join the list of the automatic ones.** One place answers "what did the import do". Only the automatic ones are saved, as before.
6. **The notification is an option, off by default**, as on the command line. The page already shows the progress to a person who looks at it.
7. **Paths are typed, not uploaded.** The server and the files are on one computer. An upload would copy a backup through the browser and hit the limit for the size of a request.
