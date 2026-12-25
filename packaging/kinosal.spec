Name:           kinosal
Version:        @VERSION@
Release:        1
Summary:        Přehrávač filmů a seriálů ze Samba serveru s knihovnou z TMDB
License:        GPL-2.0-or-later
URL:            https://github.com/krovak1/kinosal
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch
Requires:       python3 >= 3.9
Requires:       python3-pyqt6
Requires:       python3-requests
Requires:       python3-smbprotocol
Requires:       mpv-libs
Recommends:     python3-guessit
Recommends:     python3-mpv
Recommends:     python3-pysmb
Recommends:     python3-pychromecast
Recommends:     samba-client

%description
Kinosál je přehrávač ve stylu Infuse: prochází sdílené složky na Samba
serveru, rozpozná filmy a seriály, stáhne plakáty, popisy a herce z TMDB
a přehrává přes libmpv. Pamatuje si, kde jste skončili.

%prep
%autosetup

%build

%install
mkdir -p %{buildroot}%{_datadir}/kinosal %{buildroot}%{_bindir} \
         %{buildroot}%{_datadir}/applications %{buildroot}%{_datadir}/icons/hicolor/scalable/apps
cp -r kinosal data vendor kinosal.py %{buildroot}%{_datadir}/kinosal/
cat > %{buildroot}%{_bindir}/kinosal <<'LAUNCH'
#!/bin/sh
exec python3 /usr/share/kinosal/kinosal.py "$@"
LAUNCH
chmod 755 %{buildroot}%{_bindir}/kinosal
install -m644 data/kinosal.desktop %{buildroot}%{_datadir}/applications/kinosal.desktop
install -Dm644 data/kinosal-server.service %{buildroot}%{_prefix}/lib/systemd/user/kinosal-server.service
install -m644 data/kinosal.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/kinosal.svg

%files
%{_bindir}/kinosal
%{_prefix}/lib/systemd/user/kinosal-server.service
%{_datadir}/kinosal
%{_datadir}/applications/kinosal.desktop
%{_datadir}/icons/hicolor/scalable/apps/kinosal.svg
