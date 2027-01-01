# PSA NAC Emulator

**Faire tourner sur un PC Linux le logiciel d'un NAC, l'autoradio tactile des voitures PSA / Stellantis (Peugeot, Citroën, DS, Opel, Vauxhall), pour développer et essayer des mods sans la voiture.**

L'émulateur prend le dump de *votre* NAC et exécute ses vrais programmes sous QEMU : les écrans tactiles d'usine, le service Android Auto, la pile CAN. Autour, il simule ce à quoi le NAC parle : la voiture sur le bus CAN, le combiné d'instruments, les touches de la planche de bord et du volant, un téléphone.

![Le poste de conduite : combiné simulé, vrai écran du NAC, touches et bus CAN](docs/img/cockpit.webp)

*[English version](README.md). Les documents liés depuis cette page (`docs/`, README des dossiers) n'existent qu'en anglais.*

> [!IMPORTANT]
> **Aucun micrologiciel n'est dans ce dépôt, et aucun n'est téléchargé.** Il ne contient que du code d'émulation : des shims, des remplaçants du matériel absent, une voiture simulée. Il vous faut le dump d'un NAC qui vous appartient ([docs/DUMP.md](docs/DUMP.md)). Ne partagez et ne publiez jamais un dump : il contient du logiciel propriétaire et des données personnelles.

## Pourquoi

Un mod pour le NAC s'essaie d'habitude dans la voiture : c'est lent, et une erreur peut laisser l'écran noir. Ici vous avez, sur votre bureau :

- les **vrais programmes** de votre micrologiciel : un patch qui marche ici a été essayé face au vrai code ;
- un **shell root**, tous les journaux, `strace`, un débogueur, un bus CAN qu'on peut lire et écrire ;
- un système que vous **ne pouvez pas briquer** : chaque lancement repart de votre dump, qui n'est que lu.

## Captures

Dans chaque image, l'écran du NAC (1920x720) est dessiné par les programmes d'usine d'un dump, qui tournent dans l'émulateur. La fenêtre autour, le combiné et les panneaux sont dessinés par ce projet. Ce NAC démarre en français ; là où ses écrans sont en anglais, on a fait demander l'anglais par la voiture simulée (`hmi-ctl car VEHICLE_LANGUAGE=1`).

Les écrans du NAC, avec les seuls programmes d'interface d'usine (`./nac-emu hmi`) :

| Clim, qui suit la voiture simulée | Connectivité |
|---|---|
| ![Page clim](docs/img/hmi-climate.webp) | ![Page applications](docs/img/hmi-apps.webp) |
| **Réglages du véhicule** | **Réglages et profils** |
| ![Page réglages du véhicule](docs/img/hmi-driving.webp) | ![Page réglages](docs/img/hmi-settings.webp) |

Tout le micrologiciel démarré dans une machine virtuelle (`./nac-emu system`), avec la voiture simulée derrière : ce qu'on actionne à l'écran part vers la voiture, et ce que dit la voiture revient à l'écran. Ces quatre images sont en français, la langue dans laquelle ce NAC démarre :

| Clim | Fonctions de conduite |
|---|---|
| ![Page clim du système complet](docs/img/system-climate.webp) | ![Fonctions de conduite du système complet](docs/img/system-driving.webp) |
| **Réglages du véhicule** | **Applications véhicule du codage de la voiture** |
| ![Réglages du véhicule du système complet](docs/img/system-vehicle-settings.webp) | ![Applications véhicule](docs/img/system-apps.webp) |

La fenêtre du poste de conduite avec son panneau véhicule : des curseurs et des cases pour ce qu'envoie la voiture simulée.

![Poste de conduite, panneau véhicule](docs/img/cockpit-vehicle.webp)

Les vues du combiné simulé. Les formes et la disposition sont dessinées par ce projet ; les chiffres utilisent la police de la voiture, lue à l'exécution dans le dump (aucun fichier de police dans ce dépôt ; sans dump, une police sans empattement ordinaire la remplace). Pour cette image, les trames qu'envoie un NAC (guidage, un morceau avec sa pochette, un appel) ont été fabriquées par un script, comme le font les essais, et la carte et la pochette sont des images d'essai. Comme dans la voiture, la vue cadrans ne montre ni guidage ni morceau. Le combiné simulé ne dessine ni les messages d'alerte ni l'aide au stationnement.

![Six vues du combiné simulé](docs/img/cluster-views.webp)

Le bus CAN tel que le montre le poste de conduite : chaque trame avec sa source (le NAC, ou la voiture simulée), les signaux de la trame choisie, et une ligne pour envoyer une trame au NAC.

![Panneau Bus du poste de conduite](docs/img/cockpit-bus.webp)

Quatre pages du panneau BSI, le calculateur de la voiture simulée : sa clim, les options que la voiture dit avoir, les réglages qu'elle garde, ses alertes.

![Panneau BSI : clim, options, réglages, alertes](docs/img/cockpit-bsi.webp)

Android Auto dans le poste de conduite : le vrai service Android Auto du NAC face à l'application Android Auto d'un émulateur Android (sa position est simulée : Paris, avec un trajet en cours dans Google Maps). Les barres de clim de part et d'autre de l'image du téléphone sont dessinées par une fonction de clim qui n'est pas publiée ([NAC_FEATURES](#fonctions-facultatives--nac_features)) ; ici son « + » a été touché deux fois à l'écran, et le panneau BSI montre les appuis arrivant à la voiture simulée. Le combiné simulé, en vue navigation, affiche ce que la fonction 06 de nac_unchained y met : la carte que le téléphone envoie au combiné et, sur le widget de navigation du combiné, la prochaine manœuvre du trajet du téléphone.

![Poste de conduite avec Android Auto : le trajet du téléphone, les barres de clim, le panneau BSI, la carte du téléphone et sa prochaine manœuvre sur le combiné](docs/img/cockpit-android-auto.webp)

L'onglet Android Auto : l'état de la session, la musique envoyée au combiné sans téléphone, et les étapes du banc.

![Onglet Android Auto du poste de conduite](docs/img/cockpit-android-auto-tab.webp)

Une application à vous dans le menu d'usine ([`examples/menu-app`](examples/menu-app/README.md)) :

| Votre bouton dans le menu Applications | Votre page |
|---|---|
| ![Bouton d'exemple](docs/img/menu-app-button.webp) | ![Page d'exemple](docs/img/menu-app-page.webp) |

## Ce qu'on peut développer avec

- **Des patchs** du logiciel d'usine : modifier une page QML, un script ou un fichier de configuration, ou patcher un binaire, et voir le vrai programme tourner avec. `hmi --bind yours:/path/in/the/NAC` pose votre fichier sur celui d'usine le temps d'un lancement ; `nac-emu shell` exécute votre installeur dans une copie que vous avez faite (`cp -a --reflink=auto data/rootfs /var/tmp/try`), et `diff` montre ce qu'il a changé.
- **Des mods** : bibliothèques préchargées dans un programme d'usine (`--preload`), démons à côté du vrai `SensorFramework` qui lisent et envoient les signaux de la voiture, modules au format de nac_unchained (`setup --mods your/NN_Feature` les installe avec son installeur), bibliothèques dans le service Android Auto (`android-auto --first lib.so`).
- **Des applications natives** dans le menu Applications du NAC : [`examples/menu-app`](examples/menu-app/README.md) ajoute un bouton au menu d'usine et y ouvre une page QML à vous, avec le style d'usine ; affichée, ouverte et touchée dans l'émulateur. Pour la logique derrière la page, compilez un démon en C avec `nac-emu zig cc` et lancez-le avec `hmi --run`. Un programme avec sa propre fenêtre Qt 5.5 est possible aussi : [`examples/qt-app`](examples/qt-app/README.md), seul à l'écran uniquement.

Pas à pas : [docs/MODDING.md](docs/MODDING.md).

## Ce qui tourne

| Partie | Ce que c'est | Prête en |
|---|---|---|
| [`cockpit/`](cockpit/README.md) | Une fenêtre : l'écran du NAC (tactile à la souris), les touches de la planche de bord et du volant, un combiné dessiné, le bus CAN (trames, signaux, enregistrement, rejeu, injection) | quelques secondes |
| [`hmi/`](hmi/README.md) | Les programmes d'interface d'usine seuls (pages clim, réglages, applications, radio, téléphone), avec des options pour y mettre vos QML, bibliothèques et démons | 20 à 45 s |
| [`android-auto/`](android-auto/README.md) | Le service Android Auto du NAC face à la vraie application Android Auto d'un émulateur Android : vidéo, tactile, vos bibliothèques `LD_PRELOAD` | 40 s par session |
| [`car/`](car/README.md) | Le vrai `SensorFramework` du NAC et son greffon CAN, avec une voiture simulée derrière : toutes les trames que le NAC reçoit, et une réponse aux réglages et aux boutons qu'il envoie | 5 s |
| [`system/`](system/README.md) | Tout le micrologiciel démarré avec son systemd sous `qemu-system-arm` : tous les programmes du NAC à la fois, d'origine ou tels qu'un installeur les a laissés | 4 min 30 s à 9 min |
| [`cluster-media/`](cluster-media/README.md) | Le codage de votre voiture servi aux programmes d'usine, et ce que le NAC envoie au combiné pour la musique | |
| [`sensors/`](sensors/README.md) | Des trames du canal des capteurs du service Android Auto (carburant, température extérieure) | |
| [`tools/`](tools/README.md) | Un shell root dans un dossier du système (donnez-lui une copie, pour exécuter un installeur sans risque), un compilateur C réglé pour le NAC, le script de dump, l'enregistreur d'un trajet | |

### Quelle vitesse

Mesuré le 2026-12-25 sur un portable qui ne faisait rien d'autre (Core i7-1185G7, 4 cœurs et 8 threads, 15 Go, QEMU 11.2). Une page est comptée comme affichée quand une capture de l'écran correspond à une image de cette page.

| Niveau | Première page | Puis une page après sa touche | Pour quoi faire |
|---|---|---|---|
| un programme ([docs/MODDING.md](docs/MODDING.md), recette 8) | pas d'écran | | une bibliothèque ou un démon seul |
| écrans d'usine seuls, `hmi` | 22 s, `ready` après 35 s | 3 à 7 s la première fois, puis 2 à 4 s | le travail de tous les jours sur une page, une bibliothèque, un démon |
| système complet, `system` | 6 à 9 min | 33 à 51 s pendant le premier quart d'heure, puis 15 à 17 s | la dernière vérification : le vrai démarrage, tous les programmes à la fois |
| système complet, `system --light` | 4 min 30 s | 9 à 27 s | la même chose sans quatre services d'usine coûteux |
| système complet, `system --light --gpu` | 4 min 30 s | 13 à 23 s | une expérience : aucun gain |

Sur un PC occupé par autre chose, ces temps doublent ou davantage ([hmi/README.md](hmi/README.md), [system/README.md](system/README.md)).

Ce qui est réel et ce qui est simulé est indiqué dans le README de chaque dossier. En bref : les programmes, les bibliothèques, le QML et le codage de la voiture sont réels ; la puce graphique, le microcontrôleur véhicule, la voiture, le combiné et le matériel son sont remplacés.

## Essayé avec

Un seul dump ici, pour l'instant (`setup` a aussi été lancé par son propriétaire avec le dump d'un NAC sans NAND, d'une Corsa F) :

| | |
|---|---|
| Voiture | Peugeot 508 II, écran 1920x720 |
| Micrologiciel | NAC Wave 4, 44.07.33.32 |
| PC | Arch Linux et CachyOS, x86_64, QEMU 11.1 et 11.2 |

Un autre micrologiciel, une autre taille d'écran ou une autre marque peuvent demander des changements. Certaines parties le disent elles-mêmes : le tactile du banc Android Auto utilise des adresses du binaire de ce micrologiciel et les vérifie avant de s'en servir. Les retours et les patchs pour d'autres versions sont les bienvenus.

Lancés pour la 0.2.0 (2027-01-01) : `./nac-emu test`, `setup` en partant de rien, le système complet (`system --light` : modes strict et permissif, clim dans les deux sens, menu d'ingénierie, et en DS 7, en 508 hybride et en Corsa-e) et le banc Android Auto avec un téléphone (`android-auto/end_to_end.py` : 28 contrôles). Le reste a été lancé pour des versions précédentes. Pour la 0.1.4 (2026-12-27) : `./nac-emu test`, `setup` et `setup --mods` sur un clone neuf, et le banc Android Auto sans téléphone. Lancés pour la dernière fois pour la 0.1.2 (2026-12-26 ; la 0.1.3 n'a changé que la documentation) : le banc Android Auto avec un téléphone (`android-auto/end_to_end.py` : 28 contrôles) et une session à travers le poste de conduite avec un trajet guidé par le téléphone. Le reste a été lancé pour la dernière fois pour la 0.1.1 (2026-12-25 et 2026-12-26), à partir d'un clone et d'un dump : `setup` et `setup --mods` (avec un dossier de fonction), `./nac-emu test`, les écrans d'usine seuls (`hmi`, et `hmi --gpu`), le poste de conduite avec sa boîte à musique et son bouton Reboot NAC, la voiture simulée (`car`), le banc Android Auto face à un émulateur Android (`android-auto/end_to_end.py`, qui demande la fonction de clim non publiée : 28 contrôles) et à travers le poste de conduite, le système complet (`system --mods` : démarrage, commandes dans le système, commandes de la voiture, un démon installé comme fonction), `cluster-media` (`test.py today`), `sensors`, les deux exemples, et le script de dump face à un faux NAC. Lancés le 2026-12-26 sur le commit de la 0.1.2 : deux démarrages chacun de `system --mods --light`, `--mods --gpu` et `--mods --net` jusqu'à la première page (entre 4 min 22 s et 6 min 31 s, 6 min 22 s sans aucune de ces options ; une minute et demie plus tard, les unités en échec étaient les neuf du système sans option, huit avec `--light`, qui retire l'une d'elles), `android-auto/demo.py --photo` avec le téléphone virtuel (ses trois appuis de clim sont arrivés à la voiture simulée ; le téléphone était encore sur son écran de première connexion, donc aucune page d'Android Auto n'a été regardée), et les recettes de [docs/MODDING.md](docs/MODDING.md) telles qu'écrites, dans un clone neuf (la recette 9 dans l'arbre de travail). Les cas `fix` et `carplay` de `cluster-media` sont passés aussi, mais avec une fonction qui n'est pas publiée : un lecteur ne peut pas les refaire.

## Démarrage rapide

1. **Outils** (Arch ; autres distributions : [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md)) :

   ```sh
   sudo pacman -S --needed qemu-user-static bubblewrap gcc make e2fsprogs libarchive rsync git wayland dbus \
       python-dbus python-gobject python-pillow python-pytest pyside6 uv ffmpeg clang lld
   ```

2. **Un dump de votre NAC** : [docs/DUMP.md](docs/DUMP.md). Environ 7 Go sur une clé USB, fait par SSH ; le stockage du NAC n'est que lu.

3. **Installation** (quelques minutes et 8 Go ; le dump est contrôlé, puis seulement lu) :

   ```sh
   git clone https://github.com/DrumSlayers/psa-nac-emulator
   cd psa-nac-emulator
   ./nac-emu setup /path/to/nac-dump
   ```

   `/path/to/nac-dump` est le dossier créé par le script de dump, celui qui contient `MD5SUMS`, `system.tar`, `mmcblk1p1.part0000`, `mmcblk1p2.part0000…` et `mtd0.part0000` (`mmcblk1boot0.part0000` sur un NAC sans NAND) (par exemple `/run/media/$USER/DISQUE/nac-dump`). Donnez le dossier lui-même, pas un fichier qu'il contient, et laissez les noms tels que le script les a écrits.

   Vous devez voir `== checking the dump (a few minutes)`, puis une ligne `== data/…` par élément construit, et à la fin `== ready: ./nac-emu cockpit --no-phone`. Relancé, il ne construit que ce qui manque. S'il s'arrête avant :

   | Message | Que faire |
   |---|---|
   | `missing: …` | installer les outils qu'il nomme (étape 1, ou [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md)), puis relancer |
   | `not a NAC dump, FILE is missing in …` | le chemin n'est pas le dossier du dump, ou un fichier a été renommé : donner le dossier qui contient `MD5SUMS` et `system.tar` |
   | `the dump does not match its MD5SUMS` | les lignes au-dessus nomment les fichiers : les recopier depuis la clé ; si vous avez renommé un fichier, lui rendre son nom (ou corriger sa ligne dans `MD5SUMS`) |
   | `mmcblk1p3 is not in the dump` | ce n'est pas une erreur : tout marche sauf `system` |

4. **Lancement** :

   ```sh
   ./nac-emu cockpit --no-phone     # la fenêtre
   ./nac-emu test                   # essais automatiques, sans fenêtre, environ une minute
   ./nac-emu                        # toutes les commandes
   ```

   La fenêtre s'ouvre aussitôt avec le combiné simulé et les touches ; l'écran du NAC y apparaît après une demi-minute environ (sa ligne d'état passe de `starting` à `ready`). `./nac-emu test` doit finir par `all passed`.

`./nac-emu version` affiche la version ; ce qu'apporte chaque version est dans [CHANGELOG.md](CHANGELOG.md) (en anglais).

Android Auto demande deux choses de plus, un émulateur Android et [nac_unchained](https://github.com/Omelnyk55/nac_unchained) dans le système émulé : [docs/ANDROID-AUTO.md](docs/ANDROID-AUTO.md).

Laissez le dossier du dump à sa place : `setup.sh` le lie sous le nom `data/dump`, et `system/` le relit à travers ce lien quand il construit ses images. Si vous le déplacez, donnez `NAC_DUMP=/new/path` (ou relancez `./nac-emu setup /new/path`, qui le contrôle et refait le lien).

## En cas d'échec

Une ligne par cas : ce que vous voyez, quoi vérifier, quoi faire.

| Vous voyez | Vérifiez | Faites |
|---|---|---|
| `setup.sh: put the emulator in a path without spaces, outside /tmp` (mettre l'émulateur dans un chemin sans espaces, hors de /tmp) | `pwd` | clonez-le de nouveau ailleurs, par exemple sous votre dossier personnel |
| `setup.sh: missing: …` (il manque des éléments) | `./nac-emu setup --check` | installez ce qu'il liste ([docs/REQUIREMENTS.md](docs/REQUIREMENTS.md)) |
| `missing  Linux 6.7 or later`, `bubblewrap 0.10`, `not setuid` ou `user namespaces` dans `setup --check` | la ligne dit elle-même lequel | voir « Check your PC » dans [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) |
| `cockpit.sh: …/data/venv-ui/bin/python is missing, run setup.sh` (fichier absent, lancer setup.sh), de même de la part de `zig` ou de `test.sh` | `ls data/` | `./nac-emu setup DUMP` |
| `build/sysroot is missing: run src/sysroot.py` (`build/sysroot` est absent) | `ls hmi/build` | `./nac-emu setup DUMP` (il lance cette étape pour vous) |
| Une étape de `setup` n'est pas refaite après un `git pull` | `setup.sh` conserve chaque étape dont le résultat existe | supprimez ce que l'étape a produit (`hmi/build/.done` pour les écrans d'usine), relancez `setup` |
| `virtual-sf: missing …` (un élément manque) | le chemin qu'il donne | `./nac-emu setup DUMP` ; avec `CLIMD`, un chemin qui existe |
| `virtual-sf: … did not start, see RUN/*.log` (un programme n'a pas démarré) | `sf.log`, `bsi.log` dans ce dossier d'exécution | le journal dit quel programme s'est arrêté |
| `not in …: …conn_AndroidAutoProjection.out` ou `libnacu02wl.so` (android-auto ; fichier absent) | `ls data/rootfs-mods` | `./nac-emu setup --mods` ([docs/ANDROID-AUTO.md](docs/ANDROID-AUTO.md)) |
| `--gpu needs virgl_test_server` (`--gpu` a besoin de ce programme) | `command -v virgl_test_server` | installez virglrenderer, ou lancez sans `--gpu` |
| Les écrans d'usine sont lents | la ligne `drawing …` de `hmi`, ou du journal des écrans d'usine dans l'onglet Logs du cockpit | `in software` donne la raison ; avec `virgl_test_server` et une carte graphique ils sont plusieurs fois plus rapides ([hmi/README.md](hmi/README.md)) |
| `virtual-nac: … is in use by another system` (utilisé par un autre système) | le pid qu'il donne, `pgrep -af virtual-nac` | arrêtez ce système, ou donnez à celui-ci un autre `--run-dir` |
| `virtual-nac: car.py ended, see …/car.err` (la voiture simulée s'est arrêtée) | ce fichier | les dernières lignes disent pourquoi la voiture s'est arrêtée ; le système complet s'arrête avec elle |
| `A cockpit already runs with the directory …` (un poste de conduite utilise déjà ce dossier) | un autre poste de conduite est ouvert | fermez-le, ou donnez à celui-ci `--run DIR` |

Où sont les journaux :

- écrans d'usine : `RUN/log/` (un fichier par programme), `RUN/car/` pour la voiture ; RUN est `$XDG_RUNTIME_DIR/nac-emu-hmi` ou `--run-dir` ;
- lancés par le poste de conduite : `cockpit/run/factory.log`, et `$XDG_RUNTIME_DIR/nac-emu-cockpit-*/log/` ;
- système complet : `system/run/` ou `--run-dir` : `serial.log` (console), `car.err`, `bsi.log`, `car.log` ;
- voiture seule : le `--run-dir` que vous avez donné : `bsi.log`, `sf.log`, `climd.log`.

## Fonctions facultatives : `NAC_FEATURES`

`NAC_FEATURES` est un dossier de dossiers de fonctions (`NN_Name/`, au format de nac_unchained). Par défaut, c'est `features/` à la racine du dépôt, que git ignore.

Certaines sections des README des dossiers utilisent trois fonctions : `50_AA_Climate`, `51_Settings_App` et `52_AA_Cluster_Music`. Ce sont des mods de l'auteur de ce dépôt, non publiés au moment de la rédaction. Sans eux, ces sections ne s'appliquent pas ; le reste de l'émulateur fonctionne.

## Variables

| Nom | Utilisée par | Par défaut | Effet |
|---|---|---|---|
| `NAC_FEATURES` | `setup --mods`, `car`, `android-auto --climate`, `cockpit`, `hmi`, `cluster-media` | `features/` | dossier des fonctions facultatives, ci-dessus |
| `NAC_DUMP` | `system` | la cible de `data/dump` | le dossier du dump lu à la construction des images |
| `NAC_ROOTFS` | `system`, `android-auto` | `system` : `data/rootfs` (`--mods` : `data/rootfs-mods`) ; `android-auto` : `data/rootfs-mods` s'il existe, sinon `data/rootfs` | l'arborescence système à exécuter |
| `ROOTFS` | `car` | `data/rootfs` | l'arborescence système d'où SensorFramework est pris |
| `CLIMD` | `car` | `nacu50-climd` de `$NAC_FEATURES/50_AA_Climate`, s'il y est | un démon ARM lancé à côté de SensorFramework |
| `NAC_BSI` | `hmi`, `system` | `car/bsi.py` | une autre voiture simulée, mêmes options |
| `NAC_CAR` | `hmi`, `system`, `cockpit`, `android-auto`, `car` | non définie : la voiture du dump | la valeur par défaut de `--car` : marque, modèle, motorisation ([docs/CARS.md](docs/CARS.md)) |
| `NAC_P2` | `system` | `data/p2.img` | l'image de la partition de données |
| `NAC_SNAPSHOT` | `system` | `on` | `off` conserve dans les images les écritures du système invité ([system/README.md](system/README.md)) |
| `NAC_APPEND` | `system` | vide | ajouté à la ligne de commande du noyau de la machine virtuelle |
| `NAC_SMP`, `NAC_MEM` | `system` | `8`, `2048` | processeurs et mémoire (MiB) de la machine virtuelle |
| `NAC_NET_PORTS` | `system --net` | `5288` | ports TCP du PC qui mènent au NAC, sous la forme `PORT` ou `PC_PORT:NAC_PORT` |
| `NAC_LOCK` | `system` | non définie | un fichier : un démarrage attend qu'aucun autre système lancé avec le même fichier ne tourne |
| `NAC_GPU` | `hmi`, `cockpit` | non définie | non définie : les écrans d'usine dessinent avec la carte graphique du PC quand elle est utilisable, sinon en logiciel ; `0` : toujours en logiciel ; `1` : comme `hmi --gpu`, une erreur quand `virgl_test_server` manque |
| `NACU_REF`, `NACU_FEATURES`, `NACU_BASE`, `NACU_THEN` | `setup --mods` | version 1.6 ; `01 02 03 05 06 07 10` ; aucune ; aucune | version et fonctions de nac_unchained, réponse à la question de la fonction 06 sur le combiné de la voiture, commande lancée après ses installeurs ([docs/ANDROID-AUTO.md](docs/ANDROID-AUTO.md)) |
| `ANDROID_HOME` | `android-auto`, `cockpit` | `~/Android/Sdk` | où `adb` est cherché (`platform-tools/`) quand il n'est pas dans le `PATH` |
| `BENCH_SERIAL` | `android-auto`, `cockpit` | `emulator-5580` | le téléphone auquel `adb` parle |
| `PCL_ERG_LOG` | `cluster-media/erg/pcl_erg.so` (`hmi`, `system`) | non définie | définie : chaque lecture du codage est écrite sur la sortie d'erreur du programme |
| `XDG_RUNTIME_DIR` | `hmi`, `hmi-ctl`, `cockpit` | non définie : `/tmp` (`hmi`), `cockpit/run` (cockpit) | dossier parent des dossiers d'exécution `nac-emu-hmi` et `nac-emu-cockpit-*` |
| `STEP` | `tools/nac-dump-usb.sh` | `10` | secondes entre deux relevés de la progression du dump |

## Développer un mod

Ce qui passe entre votre mod et la voiture est décidé par le microcontrôleur véhicule : [docs/VUC.md](docs/VUC.md).

[docs/MODDING.md](docs/MODDING.md) contient les recettes, et dit lesquelles ont été exécutées :

- exécuter un script installeur dans une copie du système et voir ce qu'il a changé, sans voiture ;
- compiler du C pour le NAC (ARM, glibc 2.18) et le précharger dans un programme d'usine ;
- poser un fichier QML sur celui d'usine et voir la page ;
- lancer votre démon à côté du vrai `SensorFramework`, lire et envoyer des signaux CAN ;
- appuyer sur les touches de la planche de bord, changer la clim côté voiture, rejouer un trajet enregistré dans votre voiture ;
- charger votre bibliothèque dans le service Android Auto et observer ce qui part vers le téléphone.

## Comment tout s'assemble

```mermaid
flowchart LR
    dump[(your dump)] -->|setup.sh| data[data/: system, data partition, coding]
    data --> hmi[hmi: factory screens<br/>qemu-arm]
    data --> aa[android-auto: AA service<br/>qemu-arm]
    data --> sys[system: whole firmware<br/>qemu-system-arm]
    car[car: SensorFramework<br/>+ simulated car] <-->|CAN frames| hmi
    car <--> aa
    car <--> sys
    cockpit[cockpit window] --- hmi
    cockpit --- aa
    cockpit --- sys
    cockpit --- cluster[simulated instrument cluster]
    phone[Android emulator<br/>Android Auto app] <--> aa
```

Tout ce qui est extrait du dump, téléchargé ou compilé arrive dans `data/`, dans les dossiers `build/`, `run/`, `img/` et `deb/` des différentes parties, et dans quelques fichiers compilés à côté de leurs sources. Tout cela est dans `.gitignore` : ne le mettez dans aucun commit.

## Limites

- Pas de navigation (son moteur et ses cartes ne sont pas émulés), pas de son, pas de tuner radio, pas de Bluetooth, pas de Wi-Fi, pas de CarPlay.
- Le mode système complet met quatre minutes et demie à neuf minutes à afficher sa première page et 9 à 51 s à en ouvrir une autre (le tableau sous « Quelle vitesse ») ; sa navigation reste sur « loading ».
- Le modèle de la voiture est en partie supposé, d'après une seule Peugeot 508 ; chaque README sépare ce qui est prouvé de ce qui est supposé.
- Pas de médias USB, pas de GPS, pas de caméras, pas d'aide au stationnement.
- Dans le système complet, trois programmes d'usine qui attendent un matériel absent (`brsCore` pour le tuner radio, `DispMgrDaemon` pour la liaison de l'écran, `GenKit`) sont arrêtés 16 à 19 minutes après le démarrage, et les services du matériel absent sont coupés : un programme qui appelle l'un d'eux par D-Bus attend son erreur pendant 25 s ([system/README.md](system/README.md)).
- Android Auto uniquement par le transport TCP de la fonction 02 de nac_unchained : ni USB, ni sans fil.
- **Aucun téléphone ne peut encore se brancher au système complet (`system`).** Android Auto s'essaie au banc (`android-auto`, et l'onglet Android Auto du poste de conduite), une machine à part qui fait tourner le seul service Android Auto du NAC, avec la même voiture simulée.
- Avec `hmi`, aucun démon d'usine derrière les pages (Bluetooth, Wi-Fi, profils, heure).
- Le minutage n'est pas émulé : les vitesses et les délais sont ceux de qemu sur votre PC, pas ceux du NAC.

## Vocabulaire

- **NAC** : l'unité d'infodivertissement des voitures PSA / Stellantis, l'appareil que ce projet émule.
- **BSI** : le calculateur d'habitacle de la voiture ; `car/bsi.py` joue son rôle, clim comprise.
- **VuC** : le microcontrôleur véhicule du NAC, entre ses programmes et le bus CAN (`/dev/vuc_*`) ; remplacé ici.
- **DLT** : le système de journaux dans lequel écrivent les applications du NAC (`dlt-receive` le lit).
- **ERG** : le codage de la voiture tel que le NAC le stocke, servi ici par `cluster-media/erg/`.
- **SDP** : la découverte de services d'Android Auto (`ServiceDiscoveryResponse`), le premier échange d'une session.

## Mentions légales

- Ce projet n'est ni affilié à Stellantis, PSA, Peugeot, Citroën, DS Automobiles, Opel, Vauxhall, Continental, Google ou Apple, ni approuvé ou soutenu par eux. Leurs noms ne servent qu'à dire avec quoi le logiciel fonctionne.
- Il ne contient ni fichier, ni clé, ni certificat du micrologiciel, et aucun code de celui-ci hors quelques lignes citées comme repères de recherche et deux tables transcrites ([NOTICE.md](NOTICE.md) en donne la liste). Le micrologiciel que vous exécutez est celui d'un appareil qui vous appartient, lu depuis votre propre dump ; il vous revient d'avoir le droit de le faire là où vous vivez.
- Les informations d'interface (positions des signaux CAN, formats de messages, quelques adresses de fonctions) ont été trouvées en analysant un autoradio à des fins d'interopérabilité ; les noms des signaux viennent de [PSA-RE](https://github.com/prototux/PSA-RE). Détails : [NOTICE.md](NOTICE.md).
- Une voiture n'est pas un jouet. Ce qui marche dans un émulateur peut quand même échouer dans une voiture : essayez un mod à l'arrêt, gardez un moyen de revenir en arrière, et ne mettez jamais sur la route quelque chose qui touche aux fonctions de conduite ou de sécurité. Aucune garantie d'aucune sorte, voir la licence.

## Remerciements

- [nac_unchained](https://github.com/Omelnyk55/nac_unchained) : les mods que cet émulateur devait essayer à l'origine, et le transport sur lequel repose son banc Android Auto. Téléchargé par `setup.sh --mods` à votre demande, jamais redistribué ici.
- [PSA-RE](https://github.com/prototux/PSA-RE) : noms et échelles des signaux CAN.
- [open-my-nac](https://github.com/ludwig-v/open-my-nac) : accès root à un NAC.
- [@morcibacsi](https://github.com/morcibacsi) : les règles du microcontrôleur du véhicule.
- [@hartrusion](https://github.com/hartrusion) : le NAC sans NAND, la carte graphique, le menu d'ingénierie, le clavier qui clignotait.
- QEMU, Debian, Mesa, Zig, bubblewrap.

Le développement de ce projet a été assisté par IA (Claude Opus 5.6 et Mythos 5.2, d'Anthropic).

## Licence

[GPL-3.0-or-later](LICENSE). Copyright © 2026 DrumSlayer.
