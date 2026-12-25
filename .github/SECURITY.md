# Security policy

## Supported versions

Only the latest commit on `main` receives security fixes. Update to it before
reporting.

## Reporting a vulnerability

Report vulnerabilities privately through the
[private report form](https://github.com/sravioli/groovedex/security/advisories/new).
Do not open a public issue or pull request for a vulnerability.

Include the output of `groovedex -V`, the commit, your distribution, and the steps
that show the problem. Never include your slskd API key or Genius token.

Examples of what counts:

- the page answers another computer, or obeys a request from another website
- a saved key or token appears on the page, in a log, or in a backup
- a file name, a tag, a playlist, or an answer from a service makes groovedex run
  a command, or write outside its folders
- a file from Soulseek does harm because groovedex opened it

Report problems in beets, slskd, or FFmpeg to those projects.

The maintainer will acknowledge the report, keep you updated on the fix, and
credit you in the advisory unless you ask not to be named.
