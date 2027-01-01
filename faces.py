"""Where each character's face is in their splash art, so that it can be kept in view.

Noted by eye, one by one: a program that looks for faces also finds the ones on hats, spirits and lamps. For someone new, add
a line: open their splash art, and give the middle of the face in percent of its width and height. Without one they're placed
as most characters stand."""

import re

USUAL = 0.51, 0.27  # where most of them are
HEAD = 0.072  # from the middle of the face to the top of the hair, of the art's height

FACES = {  # the picture's name in the game -> percent across, percent down
    "Aino": (48.5, 37.5), "Albedo": (52.7, 26.5), "Alhatham": (50.5, 23.4), "Aloy": (43.9, 26.7),
    "Alyosha": (49.8, 30.2), "Ambor": (49.1, 31.9), "Anastasya": (48.1, 29), "Arlecchino": (49.7, 24.4),
    "Ayaka": (50.2, 27.4), "Ayato": (47.9, 22.7), "Baizhuer": (48.8, 27.9), "Barbara": (50, 27.2),
    "Beidou": (50.7, 24.1), "Bennett": (56.3, 35.4), "Candace": (49.7, 30), "Charlotte": (51, 33),
    "Chasca": (50.5, 25.8), "Chevreuse": (49.3, 41), "Chiori": (51.2, 24.4), "Chongyun": (50.6, 29.3),
    "Citlali": (51, 29.5), "Clorinde": (51.2, 29.7), "Collei": (45.8, 26.7), "Columbina": (50.1, 36.5),
    "Cyno": (50.2, 37), "Dahlia": (50, 25.3), "Danica": (53.3, 21.3), "Dehya": (50.8, 24.4), "Diluc": (50.8, 23.7),
    "Diona": (48.1, 37.7), "Dori": (50.7, 32.8), "Durin": (50.6, 27), "Emilie": (50.2, 26.2),
    "Escoffier": (51.9, 28.6), "Eula": (50, 22.2), "Faruzan": (50.4, 24.6), "Feiyan": (43.4, 27.2),
    "Fischl": (50.7, 28.3), "Flins": (46.5, 19.7), "Freminet": (52.8, 32), "Furina": (52.4, 32.6),
    "Gaming": (49.9, 30.2), "Ganyu": (50.4, 25.3), "Gorou": (50.1, 27.9), "Heizo": (51.5, 28.1), "Hutao": (57.2, 30),
    "Iansan": (47.9, 42.9), "Ifa": (53.8, 34.7), "Illuga": (45.7, 31), "Ineffa": (50.4, 24.6), "Itto": (50.7, 24.8),
    "Jahoda": (47.5, 27.9), "Kachina": (51.5, 28), "Kaeya": (52.5, 21.3), "Kaveh": (50.5, 23.2),
    "Kazuha": (48.6, 23.4), "Keqing": (51, 26.5), "Kinich": (45, 36), "Klee": (50.4, 43.5), "Kokomi": (49.4, 28.3),
    "Lanyan": (47.2, 24.1), "Lauma": (49.1, 27.6), "Layla": (50.5, 32), "Linette": (50.2, 30.7),
    "Liney": (50.9, 27.9), "Linnea": (54.3, 25.5), "Lisa": (50.6, 23.4), "Liuyun": (52.1, 22.7),
    "Lohen": (50.1, 20.4), "MarionetteNew": (49.5, 34.2), "Mavuika": (46.5, 41.5), "Mika": (50.7, 25.5),
    "Mitya": (49.4, 30), "Mizuki": (49.9, 28.3), "Momoka": (46.8, 25.3), "Mona": (51.4, 26.5),
    "Mualani": (50.7, 24.8), "Nahida": (48.4, 43.3), "Navia": (50, 28.1), "Nefer": (49.4, 30),
    "Neuvillette": (50.5, 23), "Nicole": (49.5, 30.9), "Nilou": (49.1, 31.6), "Ningguang": (50.6, 22),
    "Noel": (50.9, 26.9), "Odette": (49.3, 31.9), "Olorun": (50.6, 23.2), "Pingmo": (48.8, 30.2),
    "PlayerBoy": (53.3, 16.4), "PlayerGirl": (48.1, 13.1), "Prune": (49.8, 27.9), "Qin": (50.6, 23.4),
    "Qingping": (51.9, 24.8), "Qiqi": (49.9, 38.9), "Razor": (53.5, 30), "Rosaria": (49.1, 24.6),
    "Sara": (50.7, 22.5), "Sayu": (55.9, 35.4), "Sethos": (50.2, 26.9), "Shenhe": (50.2, 23.9),
    "Shinobu": (52.9, 28.3), "Shougun": (48.1, 24.8), "Sigewinne": (48.4, 46.8), "SkirkNew": (49.3, 24.4),
    "Sucrose": (50.9, 25), "Tartaglia": (49.7, 30.2), "Tighnari": (49.5, 24.8), "Tohma": (47.7, 29),
    "Valeriy": (43.4, 30), "Varesa": (49.8, 27.2), "Varka": (51.3, 20.6), "Venti": (48.1, 28.8), "Vesna": (50, 25.3),
    "Vodyanitsa": (54.5, 45.2), "Wanderer": (50.4, 32.8), "Wriothesley": (53, 21), "Xiangling": (46.4, 28.1),
    "Xiao": (49, 39.8), "Xilonen": (49.5, 25), "Xingqiu": (50.8, 24.8), "Xinyan": (51.2, 27.9), "Yae": (47.2, 24.4),
    "Yaoyao": (51.1, 35.4), "Yelan": (50.4, 25.5), "Yoimiya": (50.1, 27.2), "Yunjin": (50.5, 28.1),
    "Zhongli": (48.4, 21.8), "Zibai": (46.5, 20.6),
}


def face(splash):
    """(how far across, how far down) the face is in the splash art at an address, from 0 to 1."""
    name = re.search(r"UI_Gacha_AvatarImg_(\w+)", splash or "")
    x, y = FACES.get(name[1] if name else None, (USUAL[0] * 100, USUAL[1] * 100))
    return x / 100, y / 100
