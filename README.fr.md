# video-dl

[English](README.md) · **Français**

Une application de bureau et Android qui pose une fenêtre devant [yt-dlp](https://github.com/yt-dlp/yt-dlp) : vous collez un lien, vous choisissez ce que vous voulez, ça télécharge. Depuis tous les sites que yt-dlp gère, et le fichier qui en sort s'ouvre vraiment dans votre logiciel de montage.

[![CI](https://github.com/Kenshin9977/video-dl/actions/workflows/ci.yml/badge.svg)](https://github.com/Kenshin9977/video-dl/actions/workflows/ci.yml)
[![Dernière version](https://img.shields.io/github/v/release/Kenshin9977/video-dl)](https://github.com/Kenshin9977/video-dl/releases/latest)

<p align="center">
<img src="assets/screenshot-fr.png" width="420" alt="video-dl sous Windows">
</p>

## Télécharger

| Windows | macOS | Linux | Android |
|:-------:|:-----:|:-----:|:-------:|
| [Installeur](https://github.com/Kenshin9977/video-dl/releases/latest/download/video-dl-windows-setup.exe) | [video-dl-macos.dmg](https://github.com/Kenshin9977/video-dl/releases/latest/download/video-dl-macos.dmg) | [video-dl-linux](https://github.com/Kenshin9977/video-dl/releases/latest/download/video-dl-linux) | [video-dl-arm64-v8a.apk](https://github.com/Kenshin9977/video-dl/releases/latest/download/video-dl-arm64-v8a.apk) |

Sous Windows, l'installeur ajoute des raccourcis dans le menu Démarrer et sur le bureau. Si vous préférez ne rien installer, la version portable de la [page des versions](https://github.com/Kenshin9977/video-dl/releases/latest) fonctionne seule.

Toutes les [versions](https://github.com/Kenshin9977/video-dl/releases) sont ici. L'application se met à jour toute seule : les nouvelles versions se téléchargent pendant que vous l'utilisez et s'installent à l'ouverture suivante.

## Ce qu'il lui faut

**Windows** et **Android** : rien. FFmpeg, aria2c et QuickJS sont récupérés au premier lancement (Windows) ou embarqués dans l'APK.

**Linux** : installez `ffmpeg` (qui apporte `ffprobe`) depuis votre gestionnaire de paquets. Pour Intel QuickSync, ajoutez `intel-mediasdk` (apt) ou `intel-media-sdk` (pacman).

**macOS** : `brew install ffmpeg`.

## Ce qu'il fait

- **Télécharge depuis tout ce que yt-dlp gère.** [La liste](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md) est longue.
- **Reprend le lien que vous venez de copier.** Quand le champ Lien est vide et que vous revenez sur la fenêtre (ou lancez l'application), un lien du presse-papiers le remplit. Jamais par-dessus ce que vous avez tapé, jamais deux fois le même lien ; ça se désactive dans Avancé.
- **Vous rend un fichier montable.** *Prêt pour montage* remuxe la vidéo quand le codec plaît déjà à votre logiciel de montage, ce qui est instantané et sans perte, et ne réencode que lorsqu'il le faut. Les encodeurs matériels (NVENC, QuickSync, AMF, VideoToolbox) sont détectés et utilisés à la place du processeur.
- **Des préréglages** pour les cas courants : *Pour le montage* (Prêt pour montage, 1080p), *Musique* (audio seul, sans conversion), *Meilleure qualité* (la plus haute résolution, laissée telle quelle). Changez une option à la main et il affiche *Personnalisé*. Le choix est retenu.
- **Prend la qualité demandée**, et la plus proche en dessous quand elle n'existe pas.
- **Montre ce que vous allez récupérer** dès que vous collez un lien : miniature, titre, durée, et le poids de la qualité choisie (avec `~` quand le site ne donne qu'une estimation). Changez la qualité, le poids suit, sans redemander au site.
- **Audio seul**, dans le codec de votre choix. *Musique seulement* va plus loin et retire les passages qui ne sont pas de la musique, via SponsorBlock.
- **Découpe un extrait**, avec un timecode de début et de fin.
- **Des playlists entières**, ou exactement les éléments que vous désignez.
- **Les vidéos qui demandent une connexion**, avec les cookies de votre navigateur. Quand un téléchargement échoue faute de connexion, un bouton *Aide à la connexion* apparaît à côté de l'erreur et explique quoi faire (il est aussi dans Avancé, à côté de *Connexion depuis*). Sous Windows, Chrome 127+ chiffre ses cookies pour que lui seul puisse les lire : exportez un `cookies.txt` et donnez-le à l'application, ou utilisez Firefox ou Edge, qu'elle lit directement.
- **Les sous-titres**, et un proxy si vous en avez besoin.
- **Vous prévient quand c'est fini.** Une notification système quand un téléchargement se termine ou échoue pendant que la fenêtre est en arrière-plan (Windows, macOS, et Linux avec `notify-send`), et des boutons pour ouvrir le fichier ou l'afficher dans son dossier.
- **Plusieurs liens d'affilée** : le bouton `+` ouvre la file. Collez un lien ou plusieurs, et chacun affiche où il en est (en attente, en cours avec sa progression, terminé, ou en échec avec la raison), avec un bouton pour le retirer ou le réessayer. Les liens ajoutés pendant un lot le rejoignent.
- **Historique** : le bouton horloge en haut liste les 100 derniers téléchargements, avec leur date et leurs options. Ouvrez un fichier, affichez-le dans son dossier, ou téléchargez-le à nouveau avec les mêmes options. Gardé sur cet appareil seulement, sans cookies, proxy ni mots de passe.
- **Partager vers video-dl sur Android.** Depuis l'appli YouTube, un navigateur ou toute appli qui a un bouton *Partager*, choisissez video-dl : il s'ouvre, ou revient au premier plan, avec le lien déjà dans le champ. Les mots autour du lien sont ignorés.
- Les téléchargements passent par **aria2c** sur plusieurs connexions, et les deux barres, celle du téléchargement et celle du traitement, avancent vraiment.
- Français, anglais et allemand. Clair et sombre.

## Sous le capot

Le yt-dlp officiel depuis PyPI, épinglé à une version exacte. Pas de fork.

yt-dlp ne rapporte aucune progression pendant que FFmpeg tourne ni pendant qu'aria2c télécharge. Quatre extensions de ce dépôt l'ajoutent (`core/ytdlp_patch.py`, `core/ffmpegfd_progress.py`, `core/aria2c_progress.py`, `core/vk_extractor.py`), sur les points d'extension de yt-dlp lui-même. Une accroche qui cesse de s'appliquer coûte une barre de progression, jamais un téléchargement. La CI vérifie chaque accroche contre le yt-dlp installé, et le binaire packagé refuse de se construire si l'une d'elles ne s'applique plus.

L'entrée de video-dl dans le menu de partage d'Android est une extension Flet, `extensions/videodl-share-target` : un petit plugin Flutter que `flet build apk` intègre (voir `[tool.flet.android]` dans `pyproject.toml`), et qui passe le texte partagé à `gui/share_target.py`. La CI lit le manifeste de l'APK construit et échoue si l'entrée manque.

Les mises à jour de yt-dlp sont ouvertes, testées et publiées automatiquement.

## Compiler depuis les sources

Il faut Python >= 3.12, [uv](https://docs.astral.sh/uv/), et ffmpeg dans le PATH.

```bash
git clone https://github.com/Kenshin9977/video-dl.git
cd video-dl
uv sync --extra dev

uv run python main.py            # lancer
uv run python main.py --debug    # avec les logs
uv run pytest                    # les tests
```

Packager :

```bash
uv run pyinstaller specs/Windows-video-dl.spec   # ou macOS-, ou Linux-
```

## Signature du code

Le binaire Windows est signé en Authenticode et horodaté avec un certificat Certum Open Source Code Signing. Le certificat ne passe jamais par la CI : le build envoie le binaire à un hôte de signature via SSH, et la publication est refusée si Windows ne déclare pas la signature valide.

L'APK est signé avec une clé de release, et le build relit la signature dans l'APK terminé : la publication est refusée si l'empreinte n'est pas celle attendue. Android n'a pas d'autorité de certification — tous les APK sont auto-signés — donc il n'y a rien à acheter chez Certum ici, et la réputation s'attache à la clé de signature elle-même. D'où l'accueil de Play Protect à la première installation, *Play Protect n'a jamais vu d'appli de ce développeur avant* : c'est une remarque sur l'âge de la clé, pas sur l'application. Faites *Plus de détails → Installer quand même*. Le message ne disparaît que pour les applications du Play Store, et le Play Store n'accepte pas les applications qui téléchargent des vidéos depuis YouTube.

- Commits, relecture et approbation : [Kenshin9977](https://github.com/Kenshin9977)

## Vie privée

Ce programme n'envoie rien nulle part, sauf ce que vous lui demandez : récupérer la vidéo à l'URL que vous lui donnez, et vérifier ses propres mises à jour.

## Construit avec

- [yt-dlp](https://github.com/yt-dlp/yt-dlp)
- [FFmpeg](https://github.com/yt-dlp/FFmpeg-Builds)
- [aria2](https://aria2.github.io/)
- [Flet](https://flet.dev/)
- [Velopack](https://velopack.io), pour installer et mettre à jour l'application
