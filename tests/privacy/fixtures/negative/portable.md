Portable examples and legitimate system paths that must not be flagged.

- Shortcut command: /home/you/.local/bin/sumshade, ~/.local/bin/sumshade,
  $HOME/.local/share/applications/sumshade.desktop, ${XDG_DATA_HOME}/applications
- Container user: /home/tester/dist/sumshade-v0.0.0-linux-x86_64.tar.gz
- Hosted runner: /home/runner/work/sumshade/sumshade
- Scratch layout: "$scratch/home/.config" and "$scratch/home/.local/state"
- System paths: /usr/share/applications, /usr/local/share, /etc/xdg, /root,
  /tmp/sumshade-check.XXXXXX, /var/lib/apt/lists, /run/user/1000
- Public repository: https://github.com/example-owner/sumshade
- Placeholder contacts: maintainer@example.com, someone@example.org,
  12345+someone@users.noreply.github.com, bot@ci.invalid
- Local services: http://localhost:8080/ and 127.0.0.1
- Versions: Ubuntu 24.04, Weston 14.0.2, stalonetray 0.8.3-1build1, Qt 6.10.2
- Image pin: ubuntu:24.04@sha256:0000000000000000000000000000000000000000000000000000000000000000
- Public hosts: https://api.github.com/search and https://github.com/rhysd/actionlint
- Action pin: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
- Words: the password prompt, an API key setting, a token bucket.
