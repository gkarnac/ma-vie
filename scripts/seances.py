#!/usr/bin/env python3
"""
Générateur des séances narrées — Ma Vie
=======================================

SOURCE DE VÉRITÉ. Toute modification d'une séance passe par ce fichier.
Ne jamais régénérer un MP3 de mémoire : éditer ici, relancer, redéployer.

    python3 seances.py              # génère tout dans ./out
    python3 seances.py fentes       # génère une seule séance
    python3 seances.py --check      # compare les durées au déploiement

Deux méthodes de génération coexistent :

  ASSEMBLAGE  — mots générés séparément puis collés avec une durée imposée.
                Tempo garanti. Utilisée pour push-pull, fentes, core-circuit.

  SSML        — un seul appel TTS avec des <break>. La parole s'AJOUTE à la
                pause, donc le tempo n'est pas garanti. Conservée uniquement
                pour pont et gainage, qui ont été validés tels quels.
                Ne pas utiliser pour de nouvelles séances.
"""

import base64
import json
import os
import subprocess
import sys
import urllib.request

API_KEY = os.environ.get("GOOGLE_TTS_KEY")
if not API_KEY:
    sys.exit("GOOGLE_TTS_KEY absente.\n"
             "  export GOOGLE_TTS_KEY='...'  puis relancer.\n"
             "  Ne jamais écrire la clé dans ce fichier : le dépôt est public.")
VOICE   = "fr-CA-Chirp3-HD-Aoede"
RATE    = "24000"      # Hz
BITRATE = "32k"

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
TMP = os.path.join(OUT, ".tmp")

# Durées des fichiers actuellement déployés, pour --check
DEPLOYE = {
    "jeudi-push-pull.mp3": 762,
    "jeudi-fentes.mp3":    572,
    "jeudi-pont.mp3":      184,
    "jeudi-gainage.mp3":   152,
    "core-circuit.mp3":    525,
    "physio-tronc.mp3":    856,
    "physio-tronc-2.mp3":  583,
    "physio-hanches.mp3":  632,
    "physio-hanches-2.mp3": 430,
    "physio-epaules.mp3":  805,
    "physio-epaules-2.mp3": 549,
    "physio-ta.mp3":       263,
}

NUMS = ["Un", "Deux", "Trois", "Quatre", "Cinq", "Six", "Sept", "Huit",
        "Neuf", "Dix", "Onze", "Douze", "Treize", "Quatorze", "Quinze",
        "Seize", "Dix-sept", "Dix-huit", "Dix-neuf", "Vingt",
        "Vingt-et-un", "Vingt-deux", "Vingt-trois", "Vingt-quatre", "Vingt-cinq",
        "Vingt-six", "Vingt-sept", "Vingt-huit", "Vingt-neuf", "Trente",
        "Trente-et-un", "Trente-deux", "Trente-trois", "Trente-quatre", "Trente-cinq",
        "Trente-six", "Trente-sept", "Trente-huit", "Trente-neuf", "Quarante"]
# Le livre prescrit jusqu'à 40 reps pour les fentes : la liste doit suivre,
# sinon la génération tombe en IndexError au-delà de quinze.


# ── primitives ──────────────────────────────────────────────────────────

def _run(args):
    subprocess.run(args, capture_output=True)


def tts(text, out, rate=0.95, ssml=False):
    """Un appel TTS. `text` est du SSML si ssml=True."""
    payload = json.dumps({
        "input": {"ssml": text} if ssml else {"text": text},
        "voice": {"languageCode": "fr-CA", "name": VOICE},
        "audioConfig": {"audioEncoding": "MP3", "speakingRate": rate},
    }).encode()
    req = urllib.request.Request(
        f"https://texttospeech.googleapis.com/v1/text:synthesize?key={API_KEY}",
        data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        res = json.load(r)
    brut = out + ".raw.mp3"
    with open(brut, "wb") as f:
        f.write(base64.b64decode(res["audioContent"]))
    if out.endswith(".wav"):
        _run(["ffmpeg", "-y", "-i", brut, "-ar", RATE, "-ac", "1",
              "-c:a", "pcm_s16le", out])
        os.remove(brut)
    else:
        os.replace(brut, out)
    return out


def pad(src, secs, out):
    """Impose une durée exacte. C'est ce qui garantit le tempo."""
    _run(["ffmpeg", "-y", "-i", src, "-af", f"apad=whole_dur={secs}",
          "-t", str(secs), "-ar", RATE, "-ac", "1", "-c:a", "pcm_s16le", out])
    return out


def cat(files, out):
    """Concatène en ré-encodant.

    -c copy corrompt le fichier quand les bitrates diffèrent : le MP3 se coupe
    à la lecture. Au-delà de 30 entrées ffmpeg perd des segments en silence,
    d'où le découpage récursif.
    """
    if len(files) > 30:
        m = len(files) // 2
        return cat([cat(files[:m], out + ".a.wav"),
                    cat(files[m:], out + ".b.wav")], out)
    ins = sum([["-i", f] for f in files], [])
    n = len(files)
    flt = "".join(f"[{i}:a]" for i in range(n)) + f"concat=n={n}:v=0:a=1[o]"
    _run(["ffmpeg", "-y"] + ins + ["-filter_complex", flt, "-map", "[o]",
          "-ar", RATE, "-ac", "1", "-c:a", "pcm_s16le", out])
    return out


def encoder(src, out):
    """Encodage MP3 unique, à la toute fin. Assembler en MP3 ajoute du
    remplissage de trame à chaque jointure : ~0,05 s par segment, soit
    une dérive de 10 s sur une séance qui en compte 180."""
    _run(["ffmpeg", "-y", "-i", src, "-ar", RATE, "-ac", "1",
          "-b:a", BITRATE, out])
    return out


def duree(f):
    r = subprocess.run(["ffprobe", "-v", "quiet", "-show_entries",
                        "format=duration", "-of", "csv=p=0", f],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


_bips = {}

def bip(n):
    """n secondes, un bip discret par seconde. 880 Hz, 80 ms, volume 0.25."""
    if n in _bips:
        return _bips[n]
    unit = os.path.join(TMP, "_bipunit.wav")
    if not os.path.exists(unit):
        b, s = os.path.join(TMP, "_b.wav"), os.path.join(TMP, "_s.wav")
        _run(["ffmpeg", "-y", "-f", "lavfi",
              "-i", f"sine=frequency=880:sample_rate={RATE}:duration=0.08",
              "-af", "volume=0.25", "-ar", RATE, "-ac", "1", "-c:a", "pcm_s16le", b])
        _run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"anullsrc=r={RATE}:cl=mono",
              "-t", "0.92", "-ar", RATE, "-ac", "1", "-c:a", "pcm_s16le", s])
        cat([b, s], unit)
    _bips[n] = pad(cat([unit] * n, os.path.join(TMP, f"_bipraw{n}.wav")),
                   float(n), os.path.join(TMP, f"_bip{n}.wav"))
    return _bips[n]


def voix(cle, texte, rate=0.95):
    """Génère un segment parlé une seule fois et le met en cache."""
    f = os.path.join(TMP, f"v_{cle}.wav")
    if not os.path.exists(f):
        tts(texte, f, rate)
    return f


# ══════════════════════════════════════════════════════════════════════
#  PUSH-PULL — Punching Strength (livre Body Weight MA)
#  4 rounds : pompes explosives 6 reps + tirages rapides 12 reps
#  Repos 45 s. Finisher : AMRAP 90 s sur chaque mouvement.
#  Sert au JEUDI (explosif) et au LUNDI.
# ══════════════════════════════════════════════════════════════════════

PP = {
    "intro":   "Punching Strength. Circuit pompes et tirages. Quatre rounds.",
    "d_pomp":  "Pompes explosives — descends lentement en deux secondes — "
               "pousse de façon explosive — atterris avec contrôle.",
    "d_tir":   "Tirages rapides, prise basse — tire vite vers la barre — "
               "redescends avec contrôle en deux secondes.",
    "r1": "Round un.",
    "r2": "Round deux.",
    "r3": "Round trois.",
    "r4": "Round quatre. Dernier round. Tout ce que t'as.",
    "pompes":  "Pompes explosives. Six répétitions. Pars.",
    "tirages": "Tirages rapides. Douze répétitions. Pars.",
    "trans":   "Transition. Tirages.",
    "repos":   "Repos. Quarante-cinq secondes.",
    "encore":  "Encore vingt secondes.",
    "fin_p":   "Finisher. Pompes AMRAP. Quatre-vingt-dix secondes. Pars.",
    "fin_t":   "Tirages AMRAP. Quatre-vingt-dix secondes. Pars.",
    "stop":    "Stop.",
    "bravo":   "C'est fait. Beau travail.",
}

PP_REPS_POMPES  = 6    # bip 4 s / rep — explosif
PP_REPS_TIRAGES = 12   # bip 3 s / rep — rapide
PP_ROUNDS       = 4


def gen_push_pull():
    v = {k: voix(f"pp_{k}", t) for k, t in PP.items()}
    n = {i: voix(f"pp_n{i}", NUMS[i - 1] + ".") for i in range(1, 13)}

    def round_(cle, repos=True):
        p = [v[cle], v["pompes"]]
        for i in range(1, PP_REPS_POMPES + 1):
            p += [n[i], bip(4)]
        p += [v["trans"], bip(5), v["tirages"]]
        for i in range(1, PP_REPS_TIRAGES + 1):
            p += [n[i], bip(3)]
        if repos:
            p += [v["repos"], bip(25), v["encore"], bip(20)]
        return p

    parts = [v["intro"], v["d_pomp"], v["d_tir"]]
    for i in range(1, PP_ROUNDS + 1):
        parts += round_(f"r{i}", repos=(i < PP_ROUNDS))
    parts += [v["fin_p"], bip(90), v["stop"], bip(10),
              v["fin_t"], bip(90), v["stop"], v["bravo"]]
    brut = cat(parts, os.path.join(TMP, "jeudi-push-pull.wav"))
    return encoder(brut, os.path.join(OUT, "jeudi-push-pull.mp3"))


# ══════════════════════════════════════════════════════════════════════
#  FENTES — Kicking Strength
#  3 rounds, 15 reps par jambe, tempo 2-1-2 = 5 s la rep.
#  Comptes seuls : les cues « descends / maintiens / remonte » ont été
#  retirées à la demande, elles rendaient la séance stressante.
# ══════════════════════════════════════════════════════════════════════

FE = {
    "intro":  "Fentes stationnaires. Kicking Strength. Trois rounds. "
              "Alternance gauche droite.",
    "desc":   "Descente lente en quatre secondes. C'est elle qui prepare les descentes du sentier.",
    "r1":     "Round un. Jambe gauche devant. Douze repetitions. Pars.",
    "r2":     "Round deux. Jambe gauche. Pars.",
    "r3":     "Round trois. Dernier round. Jambe gauche. Pars.",
    "droite": "Jambe droite. Pars.",
    "droite_last": "Jambe droite. Dernier effort. Pars.",
    "repos":  "Repos. Trente secondes.",
    "fin":    "Terminé. Beau travail.",
}

FE_REPS  = 12
FE_DESC  = 4.0    # s - excentrique, phase qui prepare les descentes
FE_MONT  = 2.0    # s - concentrique
FE_REPOS = 30


def gen_fentes():
    """Priorite rando : c'est la descente qui detruit les jambes sur le WCT.
    L'excentrique de 4 s prime sur le nombre de repetitions."""
    v = {k: voix(f"fe_{k}", t) for k, t in FE.items()}
    desc = pad(voix("fe_v_desc", "Descends\u2026", 0.9), FE_DESC,
               os.path.join(TMP, "fe_ph_desc.wav"))
    mont = pad(voix("fe_v_mont", "Remonte\u2026", 0.9), FE_MONT,
               os.path.join(TMP, "fe_ph_mont.wav"))
    jambe = cat([desc, mont] * FE_REPS, os.path.join(TMP, "fe_jambe.wav"))

    def round_(cle, droite, repos=True):
        p = [v[cle], jambe, bip(5), v[droite], jambe]
        if repos:
            p += [v["repos"], bip(FE_REPOS)]
        return p

    parts = [v["intro"], v["desc"]]
    parts += round_("r1", "droite", True)
    parts += round_("r2", "droite", True)
    parts += round_("r3", "droite_last", False)
    parts += [v["fin"]]
    brut = cat(parts, os.path.join(TMP, "jeudi-fentes.wav"))
    return encoder(brut, os.path.join(OUT, "jeudi-fentes.mp3"))


# ══════════════════════════════════════════════════════════════════════
#  CIRCUIT GAINAGE — mardi
#  3 rounds : hollow body 20 s, levées de jambes 15 reps, dead bug 50 s.
#  Le dead bug ne fait QUE 2 séries : la physio prescrit 2 x 50 s, et il est
#  compté en TEMPS, pas en répétitions. Le round 3 s'arrête après les levées.
# ══════════════════════════════════════════════════════════════════════

CO = {
    "intro":   "Circuit gainage. Trois rounds. Hollow body hold, "
               "levées de jambes, dead bug.",
    "desc":    "Le bas du dos reste collé au sol du début à la fin.",
    "r1":      "Round un.",
    "r2":      "Round deux.",
    "r3":      "Round trois. Dernier round.",
    "hollow":  "Hollow body hold. Vingt secondes.",
    "leves":   "Levées de jambes. Quinze répétitions.",
    "deadbug": "Dead bug. Cinquante secondes. Bras et jambe opposés, "
               "sans décoller le bas du dos.",
    "trans":   "Transition.",
    "repos":   "Repos. Quarante-cinq secondes.",
    "reprise": "On repart.",
    "fin":     "Circuit terminé. Beau travail.",
}

CO_HOLLOW  = 20     # s isométrique
CO_LEVES   = 15     # reps, 1.1 s de voix + 3 bips = 4.1 s
CO_DEADBUG = 50     # s — prescription physio, en temps


def gen_core():
    v = {k: voix(f"co_{k}", t) for k, t in CO.items()}
    n = {i: pad(voix(f"co_n{i}", NUMS[i - 1] + ".", rate=1.5), 1.1,
                os.path.join(TMP, f"co_p{i}.wav")) for i in range(1, 16)}

    def round_(cle, deadbug=True, repos=True):
        p  = [v[cle], v["hollow"], bip(CO_HOLLOW)]
        p += [v["trans"], bip(5), v["leves"]]
        for i in range(1, CO_LEVES + 1):
            p += [n[i], bip(3)]
        if deadbug:
            p += [v["trans"], bip(5), v["deadbug"], bip(CO_DEADBUG)]
        if repos:
            p += [v["repos"], bip(40), v["reprise"], bip(5)]
        return p

    parts  = [v["intro"], v["desc"]]
    parts += round_("r1", deadbug=True,  repos=True)
    parts += round_("r2", deadbug=True,  repos=True)
    parts += round_("r3", deadbug=False, repos=False)
    parts += [v["fin"]]
    brut = cat(parts, os.path.join(TMP, "core-circuit.wav"))
    return encoder(brut, os.path.join(OUT, "core-circuit.mp3"))


# ══════════════════════════════════════════════════════════════════════
#  PONT FESSIER et GAINAGE LATÉRAL — méthode SSML héritée
#  Validés tels quels, conservés à l'identique. Ne pas convertir en
#  assemblage sans revalider : le tempo changerait.
# ══════════════════════════════════════════════════════════════════════

PONT_SSML = """<speak>
Pont fessier unilatéral. Trois séries de douze répétitions.
<break time="2s"/>
Sur le dos. Genoux pliés, pieds à plat. Lève une jambe, tendue vers le plafond.
Monte le bassin, serre le fessier en haut. Descends sans toucher le sol.
<break time="3s"/>
Série un. Jambe droite levée.
Un. <break time="2s"/> Deux. <break time="2s"/> Trois. <break time="2s"/> Quatre. <break time="2s"/> Cinq. <break time="2s"/> Six. <break time="2s"/> Sept. <break time="2s"/> Huit. <break time="2s"/> Neuf. <break time="2s"/> Dix. <break time="2s"/> Onze. <break time="2s"/> Douze.
<break time="20s"/>
Série deux. Jambe gauche levée.
Un. <break time="2s"/> Deux. <break time="2s"/> Trois. <break time="2s"/> Quatre. <break time="2s"/> Cinq. <break time="2s"/> Six. <break time="2s"/> Sept. <break time="2s"/> Huit. <break time="2s"/> Neuf. <break time="2s"/> Dix. <break time="2s"/> Onze. <break time="2s"/> Douze.
<break time="20s"/>
Série trois. Dernière série. Jambe droite.
Un. <break time="2s"/> Deux. <break time="2s"/> Trois. <break time="2s"/> Quatre. <break time="2s"/> Cinq. <break time="2s"/> Six. <break time="2s"/> Sept. <break time="2s"/> Huit. <break time="2s"/> Neuf. <break time="2s"/> Dix. <break time="2s"/> Onze. <break time="2s"/> Douze.
<break time="5s"/>
Terminé.
</speak>"""

GAINAGE_SSML = """<speak>
Gainage latéral. Deux sets. Gauche puis droite, cinq secondes de transition.
<break time="2s"/>
Set un. Côté gauche. Appui sur l'avant-bras gauche. Hanche décollée. Corps aligné des pieds à la tête.
Vingt secondes.
<break time="20s"/>
Transition.
<break time="5s"/>
Côté droit. Même chose.
Vingt secondes.
<break time="20s"/>
Repos.
<break time="20s"/>
Set deux. Côté gauche.
<break time="20s"/>
Transition.
<break time="5s"/>
Côté droit. Dernier effort.
<break time="20s"/>
Terminé. Beau travail.
</speak>"""


def gen_pont():
    return tts(PONT_SSML, os.path.join(OUT, "jeudi-pont.mp3"), 0.95, ssml=True)


def gen_gainage():
    return tts(GAINAGE_SSML, os.path.join(OUT, "jeudi-gainage.mp3"), 0.95, ssml=True)



# ══════════════════════════════════════════════════════════════════════
#  CIRCUIT CERVICAL — mercredi soir
#  Chin tuck 3 x 45 s, entrelacé avec la mobilité thoracique qui, elle,
#  ne se fait qu'UNE fois chacune (prescription physio : rotation 60 s,
#  extension 45 s, 1 série). L'entrelacement laisse le cou récupérer
#  entre les séries sans gonfler le volume de mobilité.
#  Bloc de récupération : ton calme, pas d'encouragements.
# ══════════════════════════════════════════════════════════════════════

CV = {
    "intro":   "Circuit cervical. Chin tuck et mobilité thoracique. "
               "Assis bien droit sur une chaise.",
    "tempo":   "Pour le chin tuck : ramène le menton vers l'arrière, "
               "maintiens trois secondes, relâche. Sans forcer.",
    "chin":    "Chin tuck. Quarante-cinq secondes.",
    "rot":     "Mobilité thoracique en rotation. Mains derrière la tête, "
               "pivote lentement à gauche puis à droite, amplitude maximale, "
               "bassin fixe. Soixante secondes.",
    "ext":     "Extension thoracique. Mains derrière la tête, ouvre la poitrine "
               "vers le haut. Quarante-cinq secondes.",
    "trans":   "Transition.",
    "fin":     "Circuit terminé.",
}

CV_CHIN = 45     # s, 3 séries — prescription physio 2, portée à 3 pour l'endurance
CV_ROT  = 60     # s, 1 série
CV_EXT  = 45     # s, 1 série


def gen_cervical():
    v = {k: voix(f"cv_{k}", t) for k, t in CV.items()}
    t5 = [v["trans"], bip(5)]
    parts = ([v["intro"], v["tempo"]]
             + [v["chin"], bip(CV_CHIN)] + t5
             + [v["rot"],  bip(CV_ROT)]  + t5
             + [v["chin"], bip(CV_CHIN)] + t5
             + [v["ext"],  bip(CV_EXT)]  + t5
             + [v["chin"], bip(CV_CHIN)]
             + [v["fin"]])
    brut = cat(parts, os.path.join(TMP, "cervical-circuit.wav"))
    return encoder(brut, os.path.join(OUT, "cervical-circuit.mp3"))



# ══════════════════════════════════════════════════════════════════════
#  COIFFE — rotations et élévations (lundi et jeudi soir)
#  Six blocs à l'élastique, tirés de la banque d'exercices :
#    rotation externe G/D 45 s, rotation interne G/D 45 s,
#    élévation latérale G/D 40 s.  Une seule série chacun, 4x/semaine.
#  Transitions de 15 s, comme dans la table : l'épaule a besoin de
#  récupérer entre les positions.
#  La consigne « doux sur l'épaule droite » vient de la physio et doit
#  être conservée telle quelle à chaque passage à droite.
# ══════════════════════════════════════════════════════════════════════

CF = {
    "intro":  "Coiffe des rotateurs, à l'élastique. Suis la voix pour le rythme.",
    "ext_g":  "Rotation externe, bras gauche. Coude collé au corps.",
    "ext_d":  "Rotation externe, bras droit. Doux sur l'épaule droite.",
    "int_g":  "Rotation interne, bras gauche.",
    "int_d":  "Rotation interne, bras droit. Surveille la douleur.",
    "elev_g": "Élévation latérale gauche. Pouce vers le bas, vider la canette.",
    "elev_d": "Élévation latérale droite. Doux sur l'épaule droite.",
    "fin":    "Rotations et élévations terminées.",
}

CF_TIRE  = 3.0   # s — phase concentrique
CF_RELAX = 5.0   # s — phase excentrique, la plus importante pour la coiffe
CF_ROT   = 6     # reps de 8 s → 48 s
CF_ELEV  = 5     # reps de 8 s → 40 s
CF_ANN   = 10.0  # s — l'annonce du bloc suivant sert aussi de repos


def gen_coiffe():
    v = {k: voix(f"cf_{k}", t) for k, t in CF.items()}
    # Les verbes rythment chaque rep : la parole EST le métronome.
    def phase(cle, texte, secs):
        brut = voix(f"cf_v_{cle}", texte, rate=0.9)
        return pad(brut, secs, os.path.join(TMP, f"cf_ph_{cle}.wav"))

    tire   = phase("tire",   "Tire…",       CF_TIRE)
    relax  = phase("relax",  "Relâche…",       CF_RELAX)
    monte  = phase("monte",  "Monte…",      CF_TIRE)
    desc   = phase("desc",   "Redescends…",    CF_RELAX)

    def bloc(cle, reps, a, b):
        ann = pad(v[cle], CF_ANN, os.path.join(TMP, f"cf_a_{cle}.wav"))
        return [ann] + [a, b] * reps

    parts = [v["intro"]]
    for cle in ("ext_g", "ext_d", "int_g", "int_d"):
        parts += bloc(cle, CF_ROT, tire, relax)
    for cle in ("elev_g", "elev_d"):
        parts += bloc(cle, CF_ELEV, monte, desc)
    parts += [v["fin"]]
    brut = cat(parts, os.path.join(TMP, "coiffe-rotations.wav"))
    return encoder(brut, os.path.join(OUT, "coiffe-rotations.mp3"))



# ══════════════════════════════════════════════════════════════════════
#  TRAPÈZES — Y puis T (lundi et jeudi soir)
#  Banque : 40 s, 1 série chacun, 4x/semaine, allongé sur le ventre,
#  pouces vers le haut. En RÉPÉTITIONS, comme le physio l'a montré :
#  5 reps de 8 s (3 s lever, 5 s redescendre), même tempo que les
#  rotations. Si les épaules remontent vers les oreilles, la forme est
#  perdue — mieux vaut redescendre que finir la série.
# ══════════════════════════════════════════════════════════════════════

TZ = {
    "y":     "Trapèzes en Y. Allongé sur le ventre, bras en Y, pouces vers le haut. "
             "Épaules loin des oreilles.",
    "t":     "Trapèzes en T. Même position, bras en croix.",
    "repos": "Repose les bras.",
    "fin":   "Trapèzes terminés.",
}

TZ_LEVE  = 3.0    # s — montée, même tempo que les rotations
TZ_DESC  = 5.0    # s — descente contrôlée
TZ_REPS  = 5      # reps de 8 s → 40 s, la durée prescrite
TZ_ANN   = 10.0   # s — annonce qui sert aussi de repos


def gen_trapezes():
    v = {k: voix(f"tz_{k}", t, 0.9) for k, t in TZ.items()}
    leve = pad(voix("tz_v_leve", "Lève…", 0.9), TZ_LEVE,
               os.path.join(TMP, "tz_ph_leve.wav"))
    desc = pad(voix("tz_v_desc", "Redescends…", 0.9), TZ_DESC,
               os.path.join(TMP, "tz_ph_desc.wav"))

    def bloc(cle):
        ann = pad(v[cle], TZ_ANN, os.path.join(TMP, f"tz_a_{cle}.wav"))
        return [ann] + [leve, desc] * TZ_REPS

    parts = bloc("y") + [pad(v["repos"], 12.0, os.path.join(TMP, "tz_r.wav"))]
    parts += bloc("t") + [v["fin"]]
    brut = cat(parts, os.path.join(TMP, "trapezes.wav"))
    return encoder(brut, os.path.join(OUT, "trapezes.mp3"))



# ======================================================================
#  PORTAGE - mardi soir, oriente West Coast Trail
#  Le sentier compte plus de 70 echelles, des champs de blocs et de
#  longues descentes. Les montees sur boite transferent aux echelles,
#  les montees sur pointes a la cheville sur terrain instable.
#  CHARGE : veste lestee uniquement, jamais d'halteres en main - la
#  traction sur les trapezes est ce qui fait tirer le cou en rando.
#  Les pointes se font SUR UNE JAMBE : la veste plafonne a 20 lb, ce
#  qui est trop leger pour un mollet sur deux jambes.
# ======================================================================

PO = {
    "intro":  "S\u00e9ance portage. Mont\u00e9es sur bo\u00eete et mont\u00e9es sur pointes. "
              "Veste lest\u00e9e, pas d'halt\u00e8res.",
    "boite":  "Mont\u00e9es sur bo\u00eete. Pied entier sur la bo\u00eete, pousse avec la jambe "
              "du dessus. Dix r\u00e9p\u00e9titions.",
    "b_g":    "Jambe gauche.",
    "b_d":    "Jambe droite.",
    "pointe": "Mont\u00e9es sur pointes, une jambe. Appuie-toi du bout des doigts "
              "pour l'\u00e9quilibre, pas pour t'aider. Quinze r\u00e9p\u00e9titions.",
    "p_g":    "Mollet gauche.",
    "p_d":    "Mollet droit.",
    "repos":  "Repos.",
    "fin":    "S\u00e9ance portage termin\u00e9e.",
}

PO_BOITE  = 10
PO_POINTE = 15
PO_SERIES = 3
PO_ANN    = 8.0


def gen_portage():
    v = {k: voix(f"po_{k}", t, 0.9) for k, t in PO.items()}
    monte  = pad(voix("po_v_monte", "Monte\u2026",    0.9), 2.0, os.path.join(TMP, "po_ph_m.wav"))
    desc   = pad(voix("po_v_desc",  "Descends\u2026", 0.9), 3.0, os.path.join(TMP, "po_ph_d.wav"))
    pmonte = pad(voix("po_v_pm",    "Monte\u2026",    0.9), 2.0, os.path.join(TMP, "po_ph_pm.wav"))
    pdesc  = pad(voix("po_v_pd",    "Descends\u2026", 0.9), 2.0, os.path.join(TMP, "po_ph_pd.wav"))

    def cote(ann, phases, reps):
        a = pad(v[ann], PO_ANN, os.path.join(TMP, f"po_a_{ann}_{reps}.wav"))
        return [a] + phases * reps

    parts = [v["intro"], v["boite"]]
    for s in range(PO_SERIES):
        parts += cote("b_g", [monte, desc], PO_BOITE)
        parts += cote("b_d", [monte, desc], PO_BOITE)
        if s < PO_SERIES - 1:
            parts += [v["repos"], bip(30)]
    parts += [v["repos"], bip(30), v["pointe"]]
    for s in range(PO_SERIES):
        parts += cote("p_g", [pmonte, pdesc], PO_POINTE)
        parts += cote("p_d", [pmonte, pdesc], PO_POINTE)
        if s < PO_SERIES - 1:
            parts += [v["repos"], bip(25)]
    parts += [v["fin"]]
    brut = cat(parts, os.path.join(TMP, "portage.wav"))
    return encoder(brut, os.path.join(OUT, "portage.mp3"))



# ==================================================================
#  MARDI — GRIP ET CHAINE POSTERIEURE
#  Sequence physiologique, pas horaire : ces deux blocs precedent le
#  portage (boite/pointes) qui suit dans la table, quand le systeme
#  nerveux et la prise sont encore frais.
#  RDL : halteres SUSPENDUS entre les reps, jamais reposes au sol.
#  Tempo controle, technique prioritaire sur la vitesse — historique
#  cervical de Nicolas, pas de circuit rapide sur ce mouvement.
# ==================================================================

RDL = {
    "intro": "Souleve de terre roumain, deux halteres. Les halteres restent "
              "suspendus entre les repetitions, jamais deposes au sol. "
              "Dos plat du debut a la fin.",
    "desc":  "Descends en poussant les hanches vers l'arriere, genoux "
              "legerement flechis, en trois secondes. Remonte en poussant "
              "les hanches vers l'avant, en deux secondes.",
    "s1":    "Serie un. Dix repetitions. Pars.",
    "s2":    "Serie deux. Pars.",
    "s3":    "Serie trois. Derniere serie. Pars.",
    "repos": "Repos. Trente secondes.",
    "fin":   "Souleve de terre termine.",
}
RDL_REPS  = 10
RDL_DESC  = 3.0
RDL_MONT  = 2.0
RDL_REPOS = 30


def gen_rdl():
    v = {k: voix(f"rdl_{k}", t, 0.9) for k, t in RDL.items()}
    desc = pad(voix("rdl_v_desc", "Descends\u2026", 0.9), RDL_DESC,
               os.path.join(TMP, "rdl_ph_desc.wav"))
    mont = pad(voix("rdl_v_mont", "Remonte\u2026", 0.9), RDL_MONT,
               os.path.join(TMP, "rdl_ph_mont.wav"))
    serie = cat([desc, mont] * RDL_REPS, os.path.join(TMP, "rdl_serie.wav"))

    def bloc(cle, repos=True):
        p = [v[cle], serie]
        if repos:
            p += [v["repos"], bip(RDL_REPOS)]
        return p

    parts = [v["intro"], v["desc"]]
    parts += bloc("s1")
    parts += bloc("s2")
    parts += bloc("s3", repos=False)
    parts += [v["fin"]]
    brut = cat(parts, os.path.join(TMP, "rdl.wav"))
    return encoder(brut, os.path.join(OUT, "rdl.mp3"))


GR = {
    "intro": "Pendaison a la barre. Grip. Trois series. Accroche-toi, "
             "epaules actives, ne relache pas passivement.",
    "s1":    "Serie un. Trente secondes.",
    "s2":    "Serie deux.",
    "s3":    "Serie trois. Derniere serie.",
    "repos": "Repos.",
    "fin":   "Grip termine.",
}
GR_TENUE = 30
GR_REPOS = 30


def gen_grip():
    v = {k: voix(f"gr_{k}", t, 0.9) for k, t in GR.items()}

    def bloc(cle, repos=True):
        p = [v[cle], bip(GR_TENUE)]
        if repos:
            p += [v["repos"], bip(GR_REPOS)]
        return p

    parts = [v["intro"]]
    parts += bloc("s1")
    parts += bloc("s2")
    parts += bloc("s3", repos=False)
    parts += [v["fin"]]
    brut = cat(parts, os.path.join(TMP, "grip.wav"))
    return encoder(brut, os.path.join(OUT, "grip.mp3"))


# ══════════════════════════════════════════════════════════════════════
#  PROGRAMME MÉLANIE GUSTIN (Axo Physio, 7 déc. 2026) — blocs A, B, C, D
#  Version validée par Nicolas le 8 déc. 2026 (voir le document du
#  programme dans le projet Vesper Archive). Circuits : 5 s de
#  transition, pas de repos fixe. 10 s seulement quand l'élastique
#  change de place (genoux ↔ chevilles).
#  Dos NEUTRE, légèrement arqué : ne pas reprendre la consigne
#  « bas du dos collé au sol » de l'ancien circuit gainage.
#  Chaque bloc existe en 3 tours (semaine normale) et en 2 tours
#  (affûtage, volume réduit).
# ══════════════════════════════════════════════════════════════════════

TOURS = {1: "Tour un.", 2: "Tour deux.", 3: "Tour trois. Dernier tour."}


def _ph(cle, texte, secs):
    """Un mot de rythme, tenu à une durée exacte."""
    return pad(voix(f"mg_v_{cle}", texte, 0.95), secs,
               os.path.join(TMP, f"mg_ph_{cle}.wav"))


def _ann(cle, texte, secs=None):
    v = voix(f"mg_{cle}", texte, 0.95)
    if secs is None:
        return v
    return pad(v, secs, os.path.join(TMP, f"mg_a_{cle}.wav"))


def _tour(t, tours):
    if tours == 2 and t == 2:
        return _ann("tour2_der", "Tour deux. Dernier tour.")
    return _ann(f"tour{t}", TOURS[t])


def _trans(secs=5):
    return [_ann("trans", "Transition."), bip(secs)]


# ── Transverse (exercices 2 et 3) — commun aux blocs A et D ───────────

def _ta(complet):
    """Activation TA 5 × 10 s, puis levée de jambe 5 par jambe × 10 s."""
    p = []
    if complet:
        p.append(_ann("ta_long", "Activation du transverse. Sur le dos, genoux pliés, "
                      "dos neutre. Expire, puis rentre le bas du ventre, de plus en "
                      "plus fort jusqu'à la fin. Cinq fois dix secondes."))
    else:
        p.append(_ann("ta_court", "Activation du transverse. Cinq fois dix secondes."))
    rentre = _ph("rentre", "Rentre…", 2.0)
    relache = _ph("relache", "Relâche.", 3.0)
    for _ in range(5):
        p += [rentre, bip(10), relache]
    p += _trans()
    if complet:
        p.append(_ann("lev_long", "Levée de jambe. Jambes allongées, plancher pelvien "
                      "et transverse engagés. Lève une jambe tendue, à trente degrés, "
                      "l'autre reste au sol. Dos et bassin immobiles. Dix secondes par "
                      "levée, en alternant."))
    else:
        p.append(_ann("lev_court", "Levée de jambe, en alternant. Dix secondes."))
    droite = _ph("lev_d", "Jambe droite.", 2.0)
    gauche = _ph("lev_g", "Jambe gauche.", 2.0)
    desc = _ph("lev_desc", "Redescends.", 3.0)
    for _ in range(5):
        p += [droite, bip(10), desc, gauche, bip(10), desc]
    return p


def gen_tronc(tours=3):
    """Bloc A — planche, activation TA, levée de jambe."""
    planche_l = _ann("pl_long", "Planche, sur les mains. Menton rentré, pieds ensemble, "
                     "corps en ligne droite, sans arquer le dos. Vingt secondes.")
    planche_c = _ann("pl_court", "Planche. Vingt secondes.")
    parts = [_ann(f"a_intro{tours}", f"Circuit tronc. {'Trois' if tours == 3 else 'Deux'} tours. "
                  "Planche, activation du transverse, levée de jambe. "
                  "Cinq secondes de transition.")]
    for t in range(1, tours + 1):
        parts.append(_tour(t, tours))
        parts += [planche_l if t == 1 else planche_c, bip(20)] + _trans()
        parts += _ta(complet=(t == 1))
        if t < tours:
            parts += _trans()
    parts.append(_ann("a_fin", "Circuit tronc terminé."))
    brut = cat(parts, os.path.join(TMP, f"tronc-{tours}.wav"))
    return encoder(brut, os.path.join(OUT, f"physio-tronc{'' if tours == 3 else '-2'}.mp3"))


def gen_rappel_ta():
    """Bloc D — un tour de transverse, sans planche."""
    parts = [_ann("d_intro", "Rappel du transverse. Un tour.")]
    parts += _ta(complet=True)
    parts.append(_ann("d_fin", "Rappel terminé."))
    brut = cat(parts, os.path.join(TMP, "rappel-ta.wav"))
    return encoder(brut, os.path.join(OUT, "physio-ta.mp3"))


# ── Bloc B — hanches (exercices 4, 5, 6) ──────────────────────────────

def gen_hanches(tours=3):
    ouvre = _ph("ouvre", "Ouvre…", 1.5)
    ferme = _ph("ferme", "Ferme…", 1.5)
    pas = {i: _ph(f"pas{i}", NUMS[i - 1] + ".", 2.0) for i in range(1, 11)}
    monte = _ph("p_monte", "Monte…", 1.5)
    p_ouv = _ph("p_ouvre", "Ouvre.", 1.0)
    p_fer = _ph("p_ferme", "Ferme.", 1.0)
    p_desc = _ph("p_desc", "Descends…", 1.5)

    def tour(t):
        p = [_tour(t, tours)]
        if t == 1:
            p.append(_ann("pl_lat_long", "Planche latérale modifiée. Élastique au-dessus "
                          "des genoux. Appui sur le coude et les genoux, bassin soulevé "
                          "toute la série. Ouvre le genou du dessus sans bouger les "
                          "hanches. Côté gauche, dix répétitions."))
        else:
            p.append(_ann("pl_lat_g", "Planche latérale, côté gauche. Dix."))
        p += [ouvre, ferme] * 10 + _trans()
        p.append(_ann("pl_lat_d", "Côté droit. Dix."))
        p += [ouvre, ferme] * 10
        p += [_ann("el_chev", "Élastique aux chevilles."), bip(10)]
        if t == 1:
            p.append(_ann("pas_long", "Pas latéraux. Position de squat, élastique tendu, "
                          "genoux poussés vers l'extérieur. Dix pas vers la droite."))
        else:
            p.append(_ann("pas_d", "Pas latéraux. Dix vers la droite."))
        p += [pas[i] for i in range(1, 11)]
        p.append(_ann("pas_g", "Dix vers la gauche."))
        p += [pas[i] for i in range(1, 11)]
        p += [_ann("el_gen", "Élastique au-dessus des genoux."), bip(10)]
        if t == 1:
            p.append(_ann("pont_long", "Pont avec ouverture. Sur le dos, genoux pliés. "
                          "Monte les hanches sans arquer le bas du dos, ouvre les genoux "
                          "en haut, puis redescends. Dix répétitions."))
        else:
            p.append(_ann("pont_c", "Pont avec ouverture. Dix."))
        p += [monte, p_ouv, p_fer, p_desc] * 10
        return p

    parts = [_ann(f"b_intro{tours}", f"Circuit hanches. {'Trois' if tours == 3 else 'Deux'} tours. "
                  "Planche latérale, pas latéraux, pont avec ouverture.")]
    for t in range(1, tours + 1):
        parts += tour(t)
        if t < tours:
            parts += _trans()
    parts.append(_ann("b_fin", "Circuit hanches terminé."))
    brut = cat(parts, os.path.join(TMP, f"hanches-{tours}.wav"))
    return encoder(brut, os.path.join(OUT, f"physio-hanches{'' if tours == 3 else '-2'}.mp3"))


# ── Bloc C — épaules (exercices 7 et 8) ───────────────────────────────

def _ph_sil(cle, texte, sil=1.5):
    """Un mot de rythme suivi d'un silence fixe (le temps de faire le mouvement)."""
    v = voix(f"mg_v_{cle}", texte, 0.95)
    return pad(v, round(duree(v) + sil, 2), os.path.join(TMP, f"mg_ps_{cle}_{sil}.wav"))


def gen_epaules(tours=3, essai=False):
    # 31 déc. 2026 : 4 commandes par répétition, narration complète à chaque
    # répétition; 0,5 s de silence après Rotation/Écarte et Rouvre/Relâche, 1 s après
    # l'élévation et la descente (≈ 9½ s par répétition).
    S = 0.5
    tourne_in = _ph_sil("ep_in", "Rotation…", S)
    tourne_ex = _ph_sil("ep_ecarte", "Écarte les mains…", S)
    L = 1.0   # élévation et descente : 1 s (demande du 31 déc.)
    eleve_in = _ph_sil("ep_eleve_bras", "Allonge et élève le bras…", L)
    eleve_ex = _ph_sil("ep_eleve_bras2", "Allonge et élève les bras…", L)
    retour_in = _ph_sil("ep_retour_coude", "Redescends et ramène le coude…", L)
    retour_ex = _ph_sil("ep_retour_coudes", "Redescends et ramène les coudes…", L)
    rouvre = _ph_sil("ep_rouvre", "Rouvre…", S)
    relache = _ph_sil("ep_relache", "Relâche…", S)
    rep_int = [tourne_in, eleve_in, retour_in, rouvre]
    rep_ext = [tourne_ex, eleve_ex, retour_ex, relache]

    def serie(rep, cle):
        return rep * 10

    def tour(t):
        p = [_tour(t, tours)]
        if t == 1:
            p.append(_ann("ri_long5", "Rotation interne. Élastique au point fixe, à la hauteur "
                          "du coude, bras collé au corps, avant-bras ouvert sur le côté. "
                          "Bras gauche, dix."))
        else:
            p.append(_ann("ri_g", "Rotation interne, bras gauche. Dix."))
        p += serie(rep_int, "in") + _trans()
        p.append(_ann("ri_d", "Bras droit. Dix."))
        p += serie(rep_int, "in") + _trans()
        if t == 1:
            p.append(_ann("re_long5", "Rotation externe. Élastique fermé aux poignets, bras "
                          "collés au corps, avant-bras vers l'avant. Dix."))
        else:
            p.append(_ann("re_c", "Rotation externe, deux bras. Dix."))
        p += serie(rep_ext, "ex")
        return p

    parts = [_ann(f"c_intro{tours}", f"Circuit épaules, à l'élastique. "
                  f"{'Trois' if tours == 3 else 'Deux'} tours. Suis la voix pour le rythme.")]
    if essai:
        parts += tour(1)[:2 + 40]
        brut = cat(parts, os.path.join(TMP, "epaules-essai.wav"))
        return encoder(brut, os.path.join(OUT, "epaules-essai.mp3"))
    for t in range(1, tours + 1):
        parts += tour(t)
        if t < tours:
            parts += _trans()
    parts.append(_ann("c_fin", "Circuit épaules terminé."))
    brut = cat(parts, os.path.join(TMP, f"epaules-{tours}.wav"))
    return encoder(brut, os.path.join(OUT, f"physio-epaules{'' if tours == 3 else '-2'}.mp3"))


# ── Plan B maison (mauvais temps) : remplace la rando, 31 déc. 2026 ─────────

def gen_planb():
    """4 blocs de 8 min de montées sur boîte avec le sac, 2 min de récupération,
    puis mollets sur la pointe des pieds 2 × 15. Échauffement et Luk Dim Boon Kwan
    restent dans Vesper (minuteries)."""
    NOMS = ["un", "deux", "trois", "quatre"]
    p = [_ann("pb_intro", "Plan B, à la maison. Quatre blocs de huit minutes de montées "
              "sur boîte, avec ton sac. Alterne les jambes à ton rythme, pose tout le "
              "pied sur la boîte, redescends en contrôle."), bip(5)]
    for k in range(4):
        go = _ann(f"pb_bloc{k + 1}", f"Bloc {NOMS[k]} sur quatre. Huit minutes. Go.")
        p.append(pad(go, 240, os.path.join(TMP, f"pb_a{k}.wav")))
        p.append(pad(_ann("pb_mi", "Quatre minutes. Mi-temps."), 210, os.path.join(TMP, "pb_mi_p.wav")))
        p.append(pad(_ann("pb_30", "Trente secondes."), 30, os.path.join(TMP, "pb_30_p.wav")))
        if k < 3:
            p.append(pad(_ann("pb_recup", "Stop. Récupère, deux minutes. Marche, bois un peu."),
                         90, os.path.join(TMP, "pb_recup_p.wav")))
            p.append(pad(_ann("pb_prep", "Trente secondes. Prépare-toi."), 25, os.path.join(TMP, "pb_prep_p.wav")))
            p.append(bip(5))
        else:
            p.append(pad(_ann("pb_fin_blocs", "Stop. C'est fait pour la boîte. Une minute, "
                              "enlève le sac."), 55, os.path.join(TMP, "pb_finb_p.wav")))
            p.append(bip(5))
    monte = _ph("pb_m", "Monte…", 2.0)
    desc = _ph("pb_d", "Descends…", 2.0)
    p.append(_ann("pb_mollets", "Mollets, sur la pointe des pieds. Deux séries de quinze, "
                  "lent et contrôlé. Série un."))
    p += [monte, desc] * 15
    p.append(pad(_ann("pb_repos", "Repos. Trente secondes."), 25, os.path.join(TMP, "pb_repos_p.wav")))
    p.append(bip(5))
    p.append(_ann("pb_s2", "Série deux."))
    p += [monte, desc] * 15
    p.append(_ann("pb_fin", "Plan B terminé. Termine avec le Luk Dim Boon Kwan, léger."))
    brut = cat(p, os.path.join(TMP, "planb.wav"))
    return encoder(brut, os.path.join(OUT, "planb-maison.mp3"))


# ── pilote ──────────────────────────────────────────────────────────────

SEANCES = {
    "push-pull": gen_push_pull,
    "fentes":    gen_fentes,
    "core":      gen_core,
    "pont":      gen_pont,
    "gainage":   gen_gainage,
    "cervical":  gen_cervical,
    "coiffe":    gen_coiffe,
    "trapezes":  gen_trapezes,
    "portage":   gen_portage,
    "rdl":       gen_rdl,
    "grip":      gen_grip,
    "tronc":     gen_tronc,
    "tronc-2":   lambda: gen_tronc(2),
    "hanches":   gen_hanches,
    "hanches-2": lambda: gen_hanches(2),
    "epaules":   gen_epaules,
    "epaules-2": lambda: gen_epaules(2),
    "ta":        gen_rappel_ta,
    "planb":     gen_planb,
}

FICHIERS = {
    "push-pull": "jeudi-push-pull.mp3",
    "fentes":    "jeudi-fentes.mp3",
    "core":      "core-circuit.mp3",
    "pont":      "jeudi-pont.mp3",
    "gainage":   "jeudi-gainage.mp3",
    "cervical":  "cervical-circuit.mp3",
    "coiffe":    "coiffe-rotations.mp3",
    "trapezes":  "trapezes.mp3",
    "portage":   "portage.mp3",
    "rdl":       "rdl.mp3",
    "grip":      "grip.mp3",
    "tronc":     "physio-tronc.mp3",
    "tronc-2":   "physio-tronc-2.mp3",
    "hanches":   "physio-hanches.mp3",
    "hanches-2": "physio-hanches-2.mp3",
    "epaules":   "physio-epaules.mp3",
    "epaules-2": "physio-epaules-2.mp3",
    "ta":        "physio-ta.mp3",
    "planb":     "planb-maison.mp3",
}


def main():
    os.makedirs(TMP, exist_ok=True)
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    check = "--check" in sys.argv
    cibles = args or list(SEANCES)

    manifeste = {}
    print(f"{'séance':12s} {'généré':>8s} {'déployé':>8s}   écart")
    for c in cibles:
        if c not in SEANCES:
            print(f"  séance inconnue : {c}")
            continue
        f = SEANCES[c]()
        d = int(round(duree(f)))
        manifeste[FICHIERS[c]] = d
        ref = DEPLOYE.get(FICHIERS[c])
        if ref:
            ecart = d - ref
            flag = "  écart normal" if abs(ecart) <= 20 else "  VÉRIFIER"
            print(f"{c:12s} {d:8d} {ref:8d} {ecart:+7d}{flag}")
        else:
            print(f"{c:12s} {d:8d}        —")

    with open(os.path.join(OUT, "durees.json"), "w") as fh:
        json.dump(manifeste, fh, indent=2, ensure_ascii=False)

    print(f"\nfichiers dans {OUT}")
    print("\nÀ REPORTER DANS index.html — champ duration du bloc correspondant :")
    for nom, d in sorted(manifeste.items()):
        ref = DEPLOYE.get(nom)
        if ref is not None and d != ref:
            print(f"  {nom:24s} duration:{ref}  ->  duration:{d}")
        else:
            print(f"  {nom:24s} duration:{d}  (inchangé)")
    print("\nLa voix Chirp3-HD n'est pas déterministe : la durée totale varie de")
    print("quelques secondes d'une génération à l'autre. Le tempo, lui, est exact —")
    print("il vient des bips et du padding, pas de la parole. Mettre à jour DEPLOYE")
    print("ci-dessus après chaque déploiement.")


if __name__ == "__main__":
    main()
