import enum
import locale


class Language(enum.Enum):
    english = enum.auto()
    french = enum.auto()
    german = enum.auto()


class GuiField(enum.Enum):
    # Main window static text
    incorrect_timestamp = enum.auto()
    invalid_url = enum.auto()
    link = enum.auto()
    is_playlist = enum.auto()
    playlist_items = enum.auto()
    start = enum.auto()
    end = enum.auto()
    subtitles = enum.auto()
    quality = enum.auto()
    quality_tooltip = enum.auto()
    framerate = enum.auto()
    framerate_tooltip = enum.auto()
    vcodec = enum.auto()
    acodec = enum.auto()
    audio_only = enum.auto()
    song_only = enum.auto()
    song_only_tooltip = enum.auto()
    destination_folder = enum.auto()
    language = enum.auto()
    indices_selected = enum.auto()
    advanced = enum.auto()
    nle_ready = enum.auto()
    nle_ready_tooltip = enum.auto()
    will_remux = enum.auto()
    will_reencode = enum.auto()
    vcodec_auto_tooltip = enum.auto()
    acodec_auto_tooltip = enum.auto()
    vcodec_original_tooltip = enum.auto()
    acodec_original_tooltip = enum.auto()
    original = enum.auto()
    original_tooltip = enum.auto()
    original_video_placeholder = enum.auto()
    original_audio_placeholder = enum.auto()
    open_folder = enum.auto()
    open_file = enum.auto()
    login_from = enum.auto()
    login_from_tooltip = enum.auto()
    login_from_none = enum.auto()
    proxy = enum.auto()
    proxy_placeholder = enum.auto()

    # Presets
    preset = enum.auto()
    preset_tooltip = enum.auto()
    preset_editing = enum.auto()
    preset_music = enum.auto()
    preset_best = enum.auto()
    preset_custom = enum.auto()

    # Link from the clipboard
    clipboard_link = enum.auto()
    clipboard_link_tooltip = enum.auto()

    # History
    history = enum.auto()
    history_empty = enum.auto()
    history_clear = enum.auto()
    history_again = enum.auto()
    history_missing = enum.auto()

    # Main window properties
    width = enum.auto()

    # Main window status
    dl_cancel = enum.auto()
    dl_error = enum.auto()
    dl_finish = enum.auto()
    theme = enum.auto()
    playlist_not_found = enum.auto()
    unsupported_url = enum.auto()
    no_encoder = enum.auto()
    error_chrome_cookies_locked = enum.auto()
    error_cookies_unreadable = enum.auto()
    error_unexpected = enum.auto()
    error_chrome_dpapi = enum.auto()
    error_login_required = enum.auto()
    error_login_required_android = enum.auto()
    error_bot_check = enum.auto()
    error_bot_check_desktop_hint = enum.auto()

    # Chrome cookie extraction (opt-in, Windows only)
    chrome_cookies_extract_button = enum.auto()
    chrome_cookies_dialog_title = enum.auto()
    chrome_cookies_dialog_body = enum.auto()
    chrome_cookies_extracting = enum.auto()
    chrome_cookies_old_warning = enum.auto()
    chrome_cookies_store_link = enum.auto()

    # Login help, shown when a download needs a login
    login_help = enum.auto()
    login_help_title = enum.auto()
    login_help_intro = enum.auto()

    # Progress window
    download = enum.auto()
    download_action = enum.auto()
    advanced_format = enum.auto()
    advanced_links = enum.auto()
    advanced_excerpt = enum.auto()
    advanced_network = enum.auto()
    process = enum.auto()
    ff_remux = enum.auto()
    ff_reencode = enum.auto()
    cancel_button = enum.auto()

    # Preparation status
    preparing = enum.auto()
    extracting_cookies = enum.auto()
    fetching_info = enum.auto()
    solving_js = enum.auto()

    # Queue
    queue_button_tooltip = enum.auto()
    queue_dialog_title = enum.auto()
    queue_dialog_hint = enum.auto()
    queue_dialog_ok = enum.auto()
    queue_dialog_clear = enum.auto()
    queue_invalid_urls = enum.auto()
    queue_add = enum.auto()
    queue_empty = enum.auto()
    queue_waiting = enum.auto()
    queue_done = enum.auto()
    queue_retry = enum.auto()
    queue_remove = enum.auto()
    queue_clear_finished = enum.auto()

    # System notification at the end of a download
    notify_done = enum.auto()
    notify_done_many = enum.auto()
    notify_failed = enum.auto()

    # Error dialog
    error_copy = enum.auto()
    error_open_log = enum.auto()
    error_close = enum.auto()
    error_click_for_details = enum.auto()

    # Update check (Android)
    check_updates = enum.auto()
    update_available = enum.auto()
    update_download = enum.auto()
    update_ignore = enum.auto()


def _get_language() -> Language:
    """
    Tries to determine the system language, fallbacks to english.
    """
    import contextlib
    import os

    lang_map = {
        "en": Language.english,
        "fr": Language.french,
        "de": Language.german,
    }

    system_language = None

    # Standard locale detection (works on desktop)
    with contextlib.suppress(Exception):
        locale.setlocale(locale.LC_ALL, "")
    system_language = locale.getlocale()[0]

    # Fallback: environment variables (works on Android where locale is broken)
    if system_language is None:
        for env_var in ("LANG", "LANGUAGE", "LC_ALL", "LC_MESSAGES"):
            val = os.environ.get(env_var, "")
            if val and val != "C" and val != "POSIX":
                system_language = val
                break

    # Fallback: Android system property
    if system_language is None:
        with contextlib.suppress(Exception):
            import subprocess

            result = subprocess.run(
                ["getprop", "persist.sys.locale"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            prop = result.stdout.strip()
            if prop:
                system_language = prop

    if system_language is None:
        return Language.english

    system_language = system_language.lower().replace("-", "_")
    for available_language in lang_map:
        if available_language in system_language:
            return lang_map[available_language]

    return Language.english


_current_language = _get_language()


def get_text(field: GuiField) -> str:
    ui_text = {
        GuiField.incorrect_timestamp: {
            Language.english: "Invalid timestamps",
            Language.french: "Temps saisis invalides",
            Language.german: "Ungültiger Zeitstempel",
        },
        GuiField.invalid_url: {
            Language.english: "Enter a valid URL",
            Language.french: "Entrer une URL valide",
            Language.german: "Gültige URL eingeben",
        },
        GuiField.link: {
            Language.english: "Link",
            Language.french: "Lien",
            Language.german: "Link",
        },
        GuiField.is_playlist: {
            Language.english: "Playlist",
            Language.french: "Playlist",
            Language.german: "Wiedergabeliste",
        },
        GuiField.playlist_items: {
            Language.english: "Indices",
            Language.french: "Index",
            Language.german: "Indizes",
        },
        GuiField.download: {
            Language.english: "Download",
            Language.french: "Téléchargement",
            Language.german: "Herunterladen",
        },
        # The button, a verb. `download` is the progress bar's label.
        GuiField.download_action: {
            Language.english: "Download",
            Language.french: "Télécharger",
            Language.german: "Herunterladen",
        },
        GuiField.advanced_format: {
            Language.english: "Format",
            Language.french: "Format",
            Language.german: "Format",
        },
        GuiField.advanced_links: {
            Language.english: "Links and playlists",
            Language.french: "Liens et playlists",
            Language.german: "Links und Playlists",
        },
        GuiField.advanced_excerpt: {
            Language.english: "Excerpt",
            Language.french: "Extrait",
            Language.german: "Ausschnitt",
        },
        GuiField.advanced_network: {
            Language.english: "Login and network",
            Language.french: "Connexion et réseau",
            Language.german: "Anmeldung und Netzwerk",
        },
        GuiField.process: {
            Language.english: "Processing",
            Language.french: "Traitement",
            Language.german: "Echtzeitverarbeitung",
        },
        GuiField.start: {
            Language.english: "Start",
            Language.french: "Début",
            Language.german: "Anfang",
        },
        GuiField.end: {
            Language.english: "End",
            Language.french: "Fin",
            Language.german: "Ende",
        },
        GuiField.subtitles: {
            Language.english: "Subtitles",
            Language.french: "Sous-titres",
            Language.german: "Untertitel",
        },
        GuiField.quality: {
            Language.english: "Max quality",
            Language.french: "Qualité max",
            Language.german: "Max. Qualität",
        },
        GuiField.quality_tooltip: {
            Language.english: "Tries to get at most this resolution if available, not guaranteed",
            Language.french: "Essaie d'obtenir au plus cette résolution si disponible, non garanti",
            Language.german: "Versucht höchstens diese Auflösung zu erhalten, falls verfügbar, nicht garantiert",
        },
        GuiField.framerate: {
            Language.english: "Max fps",
            Language.french: "IPS max",
            Language.german: "Max. Bildfrequenz",
        },
        GuiField.framerate_tooltip: {
            Language.english: "Tries to get at most this framerate if available, not guaranteed",
            Language.french: "Essaie d'obtenir au plus cette fréquence d'images si disponible, non garanti",
            Language.german: "Versucht höchstens diese Bildfrequenz zu erhalten, falls verfügbar, nicht garantiert",
        },
        GuiField.vcodec: {
            Language.english: "Target video codec",
            Language.french: "Codec vidéo cible",
            Language.german: "Ziel-Videocodec",
        },
        GuiField.acodec: {
            Language.english: "Target audio codec",
            Language.french: "Codec audio cible",
            Language.german: "Ziel-Audiocodec",
        },
        GuiField.audio_only: {
            Language.english: "Audio only",
            Language.french: "Audio seul",
            Language.german: "Nur Audio",
        },
        GuiField.song_only: {
            Language.english: "Song only",
            Language.french: "Musique seulement",
            Language.german: "Nur Lied",
        },
        GuiField.song_only_tooltip: {
            Language.english: "Uses SponsorBlock to discard any non musical section",  # noqa
            Language.french: "Utilise SponsorBlock pour retirer toutes les parties non musicales",  # noqa
            Language.german: "Verwendet SponsorBlock, um alle nicht musikalischen Abschnitte zu verwerfen",  # noqa
        },
        GuiField.destination_folder: {
            Language.english: "Destination folder",
            Language.french: "Dossier de destination",
            Language.german: "Zielordner",
        },
        GuiField.language: {
            Language.english: "Language",
            Language.french: "Langue",
            Language.german: "Sprache",
        },
        GuiField.indices_selected: {
            Language.english: "Indices selected",
            Language.french: "Index sélectionnés",
            Language.german: "Indizes ausgewählt",
        },
        GuiField.advanced: {
            Language.english: "Advanced",
            Language.french: "Avancé",
            Language.german: "Erweitert",
        },
        GuiField.nle_ready: {
            Language.english: "NLE Ready",
            Language.french: "Prêt pour montage",
            Language.german: "NLE-kompatibel",
        },
        GuiField.nle_ready_tooltip: {
            Language.english: (
                "Ensures the video is compatible with editing software (DaVinci Resolve, Premiere, etc.)"
            ),
            Language.french: (
                "S'assure que la vidéo est compatible avec les logiciels de montage (DaVinci Resolve, Premiere, etc.)"
            ),
            Language.german: (
                "Stellt sicher, dass das Video mit Schnittsoftware kompatibel ist (DaVinci Resolve, Premiere, etc.)"
            ),
        },
        GuiField.will_remux: {
            Language.english: "Remux only (fast, lossless)",
            Language.french: "Remux uniquement (rapide, sans perte)",
            Language.german: "Nur Remux (schnell, verlustfrei)",
        },
        GuiField.will_reencode: {
            Language.english: "Re-encoding required (slower)",
            Language.french: "Réencodage nécessaire (plus lent)",
            Language.german: "Neukodierung erforderlich (langsamer)",
        },
        GuiField.vcodec_auto_tooltip: {
            Language.english: (
                "Auto: keeps the original codec if NLE-compatible (h264, h265, ProRes), otherwise re-encodes to h264"
            ),
            Language.french: (
                "Auto : conserve le codec d'origine s'il est compatible"
                " NLE (h264, h265, ProRes), sinon réencode en h264"
            ),
            Language.german: (
                "Auto: behält den Original-Codec bei, wenn NLE-kompatibel"
                " (h264, h265, ProRes), sonst Neukodierung in h264"
            ),
        },
        GuiField.acodec_auto_tooltip: {
            Language.english: (
                "Auto: keeps the original codec if NLE-compatible (AAC, MP3), otherwise re-encodes to AAC"
            ),
            Language.french: (
                "Auto : conserve le codec d'origine s'il est compatible NLE (AAC, MP3), sinon réencode en AAC"
            ),
            Language.german: (
                "Auto: behält den Original-Codec bei, wenn NLE-kompatibel (AAC, MP3), sonst Neukodierung in AAC"
            ),
        },
        GuiField.vcodec_original_tooltip: {
            Language.english: ("Original: keeps the original codec, remuxes to mp4 container (fast, no re-encoding)"),
            Language.french: (
                "Original : conserve le codec d'origine, remux vers un conteneur mp4 (rapide, sans réencodage)"
            ),
            Language.german: (
                "Original: behält den Original-Codec bei, Remux in mp4-Container (schnell, keine Neukodierung)"
            ),
        },
        GuiField.acodec_original_tooltip: {
            Language.english: ("Original: keeps the audio codec as-is, no re-encoding"),
            Language.french: ("Original : conserve le codec audio tel quel, sans réencodage"),
            Language.german: ("Original: behält den Audio-Codec bei, ohne Neukodierung"),
        },
        GuiField.original: {
            Language.english: "Original",
            Language.french: "Original",
            Language.german: "Original",
        },
        GuiField.original_tooltip: {
            Language.english: "Keep original codecs (select specific streams from the source)",
            Language.french: "Conserver les codecs d'origine (sélectionner les flux depuis la source)",
            Language.german: "Original-Codecs beibehalten (Quellstreams auswählen)",
        },
        GuiField.original_video_placeholder: {
            Language.english: "Video stream",
            Language.french: "Flux vidéo",
            Language.german: "Videostream",
        },
        GuiField.original_audio_placeholder: {
            Language.english: "Audio stream",
            Language.french: "Flux audio",
            Language.german: "Audiostream",
        },
        GuiField.open_folder: {
            Language.english: "Show in folder",
            Language.french: "Afficher dans le dossier",
            Language.german: "Im Ordner anzeigen",
        },
        GuiField.open_file: {
            Language.english: "Open file",
            Language.french: "Ouvrir le fichier",
            Language.german: "Datei öffnen",
        },
        GuiField.notify_done: {
            Language.english: "Download finished",
            Language.french: "Téléchargement terminé",
            Language.german: "Download abgeschlossen",
        },
        GuiField.notify_done_many: {
            Language.english: "{count} files downloaded",
            Language.french: "{count} fichiers téléchargés",
            Language.german: "{count} Dateien heruntergeladen",
        },
        GuiField.notify_failed: {
            Language.english: "Download failed",
            Language.french: "Échec du téléchargement",
            Language.german: "Download fehlgeschlagen",
        },
        GuiField.login_from: {
            Language.english: "Login from",
            Language.french: "Connexion depuis",
            Language.german: "Anmeldung von",
        },
        GuiField.login_from_tooltip: {
            Language.english: (
                "Browser from which to retrieve login cookies. Useful if the"
                " media requires you to be logged in to access it."
            ),
            Language.french: (
                "Navigateur depuis lequel récupérer les cookies de connexion."
                " Utile dans le cas où pour accéder au média il faut être"
                " connecté à un compte."
            ),
            Language.german: (
                "Browser, von dem Login-Cookies abgerufen werden sollen."
                " Nützlich, wenn das Medium erfordert, dass Sie angemeldet"
                " sind, um darauf zuzugreifen."
            ),
        },
        GuiField.login_from_none: {
            Language.english: "None",
            Language.french: "Aucun",
            Language.german: "Keine",
        },
        GuiField.proxy: {
            Language.english: "Proxy",
            Language.french: "Proxy",
            Language.german: "Proxy",
        },
        GuiField.proxy_placeholder: {
            Language.english: "e.g. socks5://127.0.0.1:1080",
            Language.french: "ex. socks5://127.0.0.1:1080",
            Language.german: "z.B. socks5://127.0.0.1:1080",
        },
        GuiField.dl_cancel: {
            Language.english: "Download cancelled.",
            Language.french: "Téléchargement annulé.",
            Language.german: "Herunterladen abgebrochen.",
        },
        GuiField.dl_error: {
            Language.english: "An error has occurred.",
            Language.french: "Une erreur s'est produite.",
            Language.german: "Ein Fehler ist aufgetreten.",
        },
        GuiField.dl_finish: {
            Language.english: "Download finished.",
            Language.french: "Téléchargement terminé.",
            Language.german: "Herunterladen abgeschlossen.",
        },
        GuiField.ff_remux: {
            Language.english: "Remuxing",
            Language.french: "Remuxage",
            Language.german: "Remuxen",
        },
        GuiField.ff_reencode: {
            Language.english: "Re-encoding",
            Language.french: "Réencodage",
            Language.german: "Neukodierung",
        },
        GuiField.cancel_button: {
            Language.english: "Cancel",
            Language.french: "Annuler",
            Language.german: "Abbrechen",
        },
        GuiField.unsupported_url: {
            Language.english: "Unsupported URL",
            Language.french: "URL non gérée",
            Language.german: "Nicht unterstützte URL",
        },
        GuiField.no_encoder: {
            Language.english: "No capable encoder found",
            Language.french: "Aucun encodeur apte trouvé",
            Language.german: "Kein fähiger Encoder gefunden",
        },
        GuiField.preparing: {
            Language.english: "Preparing download...",
            Language.french: "Préparation du téléchargement...",
            Language.german: "Download wird vorbereitet...",
        },
        GuiField.extracting_cookies: {
            Language.english: "Extracting cookies...",
            Language.french: "Extraction des cookies...",
            Language.german: "Cookies werden extrahiert...",
        },
        GuiField.fetching_info: {
            Language.english: "Fetching video info...",
            Language.french: "Récupération des infos...",
            Language.german: "Video-Infos werden abgerufen...",
        },
        GuiField.solving_js: {
            Language.english: "Solving JS challenge...",
            Language.french: "Résolution du challenge JS...",
            Language.german: "JS-Challenge wird gelöst...",
        },
        GuiField.queue_button_tooltip: {
            Language.english: "Add URLs to queue",
            Language.french: "Ajouter des URLs à la file",
            Language.german: "URLs zur Warteschlange hinzufügen",
        },
        GuiField.queue_dialog_title: {
            Language.english: "Download queue",
            Language.french: "File de téléchargement",
            Language.german: "Download-Warteschlange",
        },
        GuiField.queue_dialog_hint: {
            Language.english: "One URL per line",
            Language.french: "Une URL par ligne",
            Language.german: "Eine URL pro Zeile",
        },
        GuiField.queue_dialog_ok: {
            Language.english: "OK",
            Language.french: "OK",
            Language.german: "OK",
        },
        GuiField.queue_dialog_clear: {
            Language.english: "Clear",
            Language.french: "Vider",
            Language.german: "Leeren",
        },
        GuiField.queue_invalid_urls: {
            Language.english: "Lines that are not links were skipped",
            Language.french: "Les lignes qui ne sont pas des liens ont été ignorées",
            Language.german: "Zeilen ohne gültigen Link wurden übersprungen",
        },
        GuiField.queue_add: {
            Language.english: "Add to the queue",
            Language.french: "Ajouter à la file",
            Language.german: "Zur Warteschlange hinzufügen",
        },
        GuiField.queue_empty: {
            Language.english: "Nothing queued. Paste one or more links above.",
            Language.french: "File vide. Collez un ou plusieurs liens ci-dessus.",
            Language.german: "Warteschlange leer. Fügen Sie oben einen oder mehrere Links ein.",
        },
        GuiField.queue_waiting: {
            Language.english: "Waiting",
            Language.french: "En attente",
            Language.german: "Wartet",
        },
        GuiField.queue_done: {
            Language.english: "Done",
            Language.french: "Terminé",
            Language.german: "Fertig",
        },
        GuiField.queue_retry: {
            Language.english: "Retry",
            Language.french: "Réessayer",
            Language.german: "Erneut versuchen",
        },
        GuiField.queue_remove: {
            Language.english: "Remove",
            Language.french: "Retirer",
            Language.german: "Entfernen",
        },
        GuiField.queue_clear_finished: {
            Language.english: "Clear finished",
            Language.french: "Retirer les terminés",
            Language.german: "Erledigte entfernen",
        },
        GuiField.error_copy: {
            Language.english: "Copy",
            Language.french: "Copier",
            Language.german: "Kopieren",
        },
        GuiField.error_open_log: {
            Language.english: "Open log",
            Language.french: "Ouvrir le log",
            Language.german: "Log öffnen",
        },
        GuiField.error_close: {
            Language.english: "Close",
            Language.french: "Fermer",
            Language.german: "Schließen",
        },
        GuiField.error_click_for_details: {
            Language.english: "Click for details",
            Language.french: "Cliquer pour les détails",
            Language.german: "Klicken für Details",
        },
        GuiField.preset: {
            Language.english: "Preset",
            Language.french: "Préréglage",
            Language.german: "Voreinstellung",
        },
        GuiField.preset_tooltip: {
            Language.english: "Sets the options below in one go",
            Language.french: "Règle les options ci-dessous d'un coup",
            Language.german: "Stellt die Optionen unten auf einmal ein",
        },
        GuiField.preset_editing: {
            Language.english: "For editing",
            Language.french: "Pour le montage",
            Language.german: "Für den Schnitt",
        },
        GuiField.preset_music: {
            Language.english: "Music",
            Language.french: "Musique",
            Language.german: "Musik",
        },
        GuiField.preset_best: {
            Language.english: "Best quality",
            Language.french: "Meilleure qualité",
            Language.german: "Beste Qualität",
        },
        GuiField.preset_custom: {
            Language.english: "Custom",
            Language.french: "Personnalisé",
            Language.german: "Benutzerdefiniert",
        },
        GuiField.clipboard_link: {
            Language.english: "Paste links from the clipboard",
            Language.french: "Coller les liens du presse-papiers",
            Language.german: "Links aus der Zwischenablage einfügen",
        },
        GuiField.clipboard_link_tooltip: {
            Language.english: "When the link field is empty, fill it with a link you just copied",
            Language.french: "Quand le champ Lien est vide, y mettre le lien que vous venez de copier",
            Language.german: "Ist das Linkfeld leer, wird ein gerade kopierter Link eingefügt",
        },
        GuiField.history: {
            Language.english: "History",
            Language.french: "Historique",
            Language.german: "Verlauf",
        },
        GuiField.history_empty: {
            Language.english: "Nothing downloaded yet.",
            Language.french: "Rien de téléchargé pour l'instant.",
            Language.german: "Noch nichts heruntergeladen.",
        },
        GuiField.history_clear: {
            Language.english: "Clear history",
            Language.french: "Effacer l'historique",
            Language.german: "Verlauf löschen",
        },
        GuiField.history_again: {
            Language.english: "Download again",
            Language.french: "Télécharger à nouveau",
            Language.german: "Erneut herunterladen",
        },
        GuiField.history_missing: {
            Language.english: "The file is no longer there",
            Language.french: "Le fichier n'est plus là",
            Language.german: "Die Datei ist nicht mehr da",
        },
        GuiField.width: {
            Language.english: 530,
            Language.french: 550,
            Language.german: 570,
        },
        GuiField.theme: {
            Language.english: "Dark mode",
            Language.french: "Mode sombre",
            Language.german: "Dunkelmodus",
        },
        GuiField.playlist_not_found: {
            Language.english: ("Playlist not found, probably private. Try setting the Cookies"),
            Language.french: ("Playlist introuvable, proablement privée. Essayez de régler l'option Cookies"),
            Language.german: (
                "Wiedergabeliste nicht gefunden, wahrscheinlich privat. Versuchen Sie die Cookies zu setzen"
            ),
        },
        # {browser}: any Chromium browser. Edge is no way out, it locks and encrypts
        # its cookies like the others; only Firefox's can be read on Windows.
        GuiField.error_chrome_cookies_locked: {
            Language.english: (
                "{browser} is locking its cookies, probably because it is open. Close it and retry, "
                "or set «Login from» to Firefox, or to None if the video needs no login."
            ),
            Language.french: (
                "{browser} verrouille ses cookies, sans doute parce qu'il est ouvert. Fermez-le et réessayez, "
                "ou réglez «Connexion depuis» sur Firefox, ou sur Aucun si la vidéo ne demande pas de compte."
            ),
            Language.german: (
                "{browser} sperrt seine Cookies, wahrscheinlich weil er geöffnet ist. Schließen Sie ihn und versuchen "
                "Sie es erneut, oder stellen Sie «Anmeldung von» auf Firefox, oder auf Keine, wenn kein Konto nötig ist."
            ),
        },
        GuiField.error_chrome_dpapi: {
            Language.english: (
                "{browser} encrypts its cookies, so they cannot be read. "
                "Set «Login from» to Firefox, or to None if the video needs no login."
            ),
            Language.french: (
                "{browser} chiffre ses cookies, ils ne peuvent pas être lus. "
                "Réglez «Connexion depuis» sur Firefox, ou sur Aucun si la vidéo ne demande pas de compte."
            ),
            Language.german: (
                "{browser} verschlüsselt seine Cookies, sie können nicht gelesen werden. "
                "Stellen Sie «Anmeldung von» auf Firefox, oder auf Keine, wenn kein Konto nötig ist."
            ),
        },
        GuiField.error_cookies_unreadable: {
            Language.english: (
                "This video needs an account, but the cookies of {browser} could not be read. "
                "Set «Login from» to Firefox, or open «Login help»."
            ),
            Language.french: (
                "Cette vidéo demande un compte, mais les cookies de {browser} n'ont pas pu être lus. "
                "Réglez «Connexion depuis» sur Firefox, ou ouvrez «Aide à la connexion»."
            ),
            Language.german: (
                "Dieses Video erfordert ein Konto, aber die Cookies von {browser} konnten nicht gelesen werden. "
                "Stellen Sie «Anmeldung von» auf Firefox, oder öffnen Sie «Anmeldehilfe»."
            ),
        },
        GuiField.error_unexpected: {
            Language.english: "Something unexpected went wrong. Try again; if it keeps happening, open the details.",
            Language.french: "Un problème inattendu est survenu. Réessayez ; si ça se répète, ouvrez les détails.",
            Language.german: (
                "Ein unerwartetes Problem ist aufgetreten. Versuchen Sie es erneut; "
                "wenn es wieder passiert, öffnen Sie die Details."
            ),
        },
        GuiField.error_login_required: {
            Language.english: (
                "Unable to extract video info. This site may require login. "
                "Use «Login from» to select your browser. "
                "For Chrome, install «Get cookies.txt LOCALLY» and select the exported file."
            ),
            Language.french: (
                "Impossible d'extraire les informations de la vidéo. Ce site nécessite peut-être une connexion. "
                "Utilisez «Connexion depuis» pour sélectionner votre navigateur. "
                "Pour Chrome, installez «Get cookies.txt LOCALLY» et sélectionnez le fichier exporté."
            ),
            Language.german: (
                "Video-Informationen konnten nicht extrahiert werden. Diese Seite erfordert möglicherweise eine Anmeldung. "
                "Nutzen Sie «Anmeldung von», um Ihren Browser auszuwählen. "
                "Für Chrome: installieren Sie «Get cookies.txt LOCALLY» und wählen Sie die exportierte Datei."
            ),
        },
        GuiField.error_login_required_android: {
            Language.english: (
                "This video needs a signed-in account (age-restricted, private or members-only), "
                "which the Android app cannot provide. The desktop app can, with «Login from»."
            ),
            Language.french: (
                "Cette vidéo demande un compte connecté (restriction d'âge, vidéo privée ou réservée aux membres), "
                "ce que l'app Android ne peut pas fournir. L'app de bureau le peut, avec «Connexion depuis»."
            ),
            Language.german: (
                "Dieses Video erfordert ein angemeldetes Konto (Altersbeschränkung, privat oder nur für Mitglieder), "
                "das die Android-App nicht bereitstellen kann. Die Desktop-App kann es, mit «Anmeldung von»."
            ),
        },
        GuiField.error_bot_check: {
            Language.english: (
                "YouTube wants to confirm you are not a robot. It usually passes on its own: "
                "try again in a few minutes, or on another network (Wi-Fi or mobile data)."
            ),
            Language.french: (
                "YouTube demande de confirmer que vous n'êtes pas un robot. Ça passe en général tout seul : "
                "réessayez dans quelques minutes, ou sur un autre réseau (Wi-Fi ou données mobiles)."
            ),
            Language.german: (
                "YouTube möchte bestätigen, dass Sie kein Roboter sind. Das legt sich meist von selbst: "
                "versuchen Sie es in ein paar Minuten erneut oder in einem anderen Netz (WLAN oder mobile Daten)."
            ),
        },
        GuiField.error_bot_check_desktop_hint: {
            Language.english: " If it persists, pick your browser in «Login from».",
            Language.french: " Si ça persiste, choisissez votre navigateur dans «Connexion depuis».",
            Language.german: " Wenn es anhält, wählen Sie Ihren Browser unter «Anmeldung von».",
        },
        GuiField.chrome_cookies_extract_button: {
            Language.english: "Select cookies.txt",
            Language.french: "Sélectionner cookies.txt",
            Language.german: "cookies.txt auswählen",
        },
        GuiField.chrome_cookies_dialog_title: {
            Language.english: "Chrome cookies",
            Language.french: "Cookies Chrome",
            Language.german: "Chrome-Cookies",
        },
        GuiField.chrome_cookies_dialog_body: {
            Language.english: (
                "On Windows, Chrome, Brave, Edge and the like lock or encrypt their cookies. Firefox is the simplest choice.\n\n"
                "To use the login of one of them:\n"
                "  1. Install «Get cookies.txt LOCALLY» from the Chrome Web Store (link below)\n"
                "  2. Click the extension icon and choose «Export All Cookies»\n"
                "  3. Click «Select cookies.txt» below and choose that file"
            ),
            Language.french: (
                "Sous Windows, Chrome, Brave, Edge et les autres verrouillent ou chiffrent leurs cookies. Firefox est le choix le plus simple.\n\n"
                "Pour utiliser la connexion de l'un d'eux :\n"
                "  1. Installez «Get cookies.txt LOCALLY» depuis le Chrome Web Store (lien ci-dessous)\n"
                "  2. Cliquez sur l'icône de l'extension et choisissez «Export All Cookies»\n"
                "  3. Cliquez sur «Sélectionner cookies.txt» ci-dessous et choisissez ce fichier"
            ),
            Language.german: (
                "Unter Windows sperren oder verschlüsseln Chrome, Brave, Edge und ähnliche ihre Cookies. Firefox ist die einfachste Wahl.\n\n"
                "Um die Anmeldung eines dieser Browser zu nutzen:\n"
                "  1. Installieren Sie «Get cookies.txt LOCALLY» aus dem Chrome Web Store (Link unten)\n"
                "  2. Klicken Sie auf das Erweiterungssymbol und wählen Sie «Export All Cookies»\n"
                "  3. Klicken Sie unten auf «cookies.txt auswählen» und wählen Sie diese Datei"
            ),
        },
        GuiField.chrome_cookies_extracting: {
            Language.english: "No file selected",
            Language.french: "Aucun fichier sélectionné",
            Language.german: "Keine Datei ausgewählt",
        },
        GuiField.chrome_cookies_old_warning: {
            Language.english: "⚠ Cookies file is {days} days old. Re-export if downloads fail.",
            Language.french: "⚠ Le fichier de cookies a {days} jours. Ré-exportez-le si les téléchargements échouent.",
            Language.german: "⚠ Cookies-Datei ist {days} Tage alt. Exportieren Sie erneut, wenn Downloads fehlschlagen.",
        },
        GuiField.check_updates: {
            Language.english: "Check for updates",
            Language.french: "Vérifier les mises à jour",
            Language.german: "Nach Updates suchen",
        },
        GuiField.update_available: {
            Language.english: "Version {version} is available.",
            Language.french: "La version {version} est disponible.",
            Language.german: "Version {version} ist verfügbar.",
        },
        GuiField.update_download: {
            Language.english: "Download",
            Language.french: "Télécharger",
            Language.german: "Herunterladen",
        },
        GuiField.update_ignore: {
            Language.english: "Ignore",
            Language.french: "Ignorer",
            Language.german: "Ignorieren",
        },
        GuiField.chrome_cookies_store_link: {
            Language.english: "Open «Get cookies.txt LOCALLY» in Chrome Web Store",
            Language.french: "Ouvrir «Get cookies.txt LOCALLY» dans le Chrome Web Store",
            Language.german: "«Get cookies.txt LOCALLY» im Chrome Web Store öffnen",
        },
        GuiField.login_help: {
            Language.english: "Login help",
            Language.french: "Aide à la connexion",
            Language.german: "Anmeldehilfe",
        },
        GuiField.login_help_title: {
            Language.english: "Videos that need a login",
            Language.french: "Vidéos qui demandent une connexion",
            Language.german: "Videos, die eine Anmeldung erfordern",
        },
        GuiField.login_help_intro: {
            Language.english: (
                "Some videos only play for a signed-in account: age-restricted, private or members-only. "
                "video-dl can use the login of one of your browsers. Sign in to the site in that browser, "
                "then pick the browser in «Login from», under Advanced."
            ),
            Language.french: (
                "Certaines vidéos ne sont visibles qu'avec un compte connecté : restriction d'âge, vidéo privée "
                "ou réservée aux membres. video-dl peut utiliser la connexion d'un de vos navigateurs. "
                "Connectez-vous au site dans ce navigateur, puis choisissez-le dans «Connexion depuis», "
                "dans Avancé."
            ),
            Language.german: (
                "Manche Videos sind nur mit einem angemeldeten Konto abspielbar: Altersbeschränkung, privat "
                "oder nur für Mitglieder. video-dl kann die Anmeldung eines Ihrer Browser verwenden. Melden Sie "
                "sich in diesem Browser bei der Seite an und wählen Sie ihn dann unter Erweitert in «Anmeldung von»."
            ),
        },
    }
    return ui_text[field][_current_language]  # ty: ignore[invalid-explicit-return]


_available_languages = {
    Language.english: "\U0001f1ec\U0001f1e7",
    Language.french: "\U0001f1eb\U0001f1f7",
    Language.german: "\U0001f1e9\U0001f1ea",
}

_language_from_name = {name: lang for lang, name in _available_languages.items()}


def get_available_languages_name() -> list[str]:
    """
    Returns a list of all the available languages in a human-readable form.
    """
    return list(_available_languages.values())


def get_current_language_name() -> str:
    """
    Get the name of the current language.
    """
    return _available_languages[_current_language]


def set_current_language(name: str) -> None:
    """
    Set the current language.

    "name" must be available, else no changes will be made.
    """
    if name not in _language_from_name:
        return
    global _current_language
    _current_language = _language_from_name[name]
