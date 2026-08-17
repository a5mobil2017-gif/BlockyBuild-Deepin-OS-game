"""
MINECRAFT LITE - Big World Update (Vylepsena verze)
-----------------------------------------------------
Puvodni hra rozsirena o:
  - velky svet s kopci, dvema biomy (travnaty / pousty) a jezerem s piscitou plazi
  - stromy generovane po svete (z listi muze pri tezbe vypadnout jablko)
  - NPC: mirumilovni vesnicane (utikaji pred zombiky) + nepratelsti zombici,
    kteri v noci vidi dal a obcas se jich v noci zrodi vic (do stanoveneho limitu)
  - zbrane: mec a sekera na blizko, pistole s naboji na dalku (rucni zbran ma
    cooldown, aby nesla spamovat) + viditelna prvoosobni ruka drzici predmet
  - umistitelny nabytek (pochoden, stul, zidle, postel, truhla)
  - plnohodnotny inventar (hotbar + batoh) s UI
  - zdravi hraze, hlad (klesa v case, jde doplnit jablkem klavesou F,
    bez jidla hrozi hladoveni a postupne poskozeni), poskozeni, umrti a respawn
  - tezba bloku podle tvrdosti (kamen/drevo vyzaduji vice uderu nez travu)
  - optimalizace: svet je rozdeleny na chunky a vzdalene casti sveta se
    docasne vypinaji (culling), coz umoznuje vetsi svet bez ztraty FPS

Cely soubor je porad obalen v try/except na klicovych mistech (input,
update NPC...), aby jedna nezachycena vyjimka nezamrazila celou hru,
presne jak to bylo v puvodni verzi.
"""

import random
import json
import os
import math
from ursina import *
from ursina.prefabs.first_person_controller import FirstPersonController

app = Ursina()

# --- Nastaveni okna ---
window.title = 'Minecraft Lite - Big World Edition (Vylepsena verze)'
window.borderless = False
window.fullscreen = False
window.exit_button.visible = False
window.fps_counter.enabled = True


# --- Pomocna funkce pro barvy (0-255 -> 0-1, stejny styl jako puvodni kod) ---
def rgb255(r, g, b):
    return color.rgb(r / 255, g / 255, b / 255)


# =====================================================================
# GLOBALNI PROMENNE / NASTAVENI HRY
# =====================================================================
blocks_data = {}
world_voxels = {}
player = None
day_time = 0.0
light_blend = 1.0        # 1 = plny den, 0 = plna noc (pocita se v update())
game_paused = False
inventory_open = False

WORLD_RADIUS = 22       # polomer sveta (diky chunk cullingu jde bezpecne zvetsit)
TREE_CHANCE = 0.035     # pravdepodobnost stromu na jednom travnatem policku
MAX_BLOCKS = 20000      # pojistka proti neomezenemu rustu poctu entit
ZOMBIE_AGGRO_RANGE = 8  # na jakou vzdalenost si zombie vsimne hrace ve dne
MINING_RANGE = 6        # jak daleko lze tezit / stavet

HOTBAR_SIZE = 9
INVENTORY_SLOTS = 27    # 9 hotbar + 18 batoh

ARROW_TO_WASD = {
    'up arrow': 'w',
    'down arrow': 's',
    'left arrow': 'a',
    'right arrow': 'd',
}

# --- Definice vsech predmetu ve hre ---
ITEMS = {
    'grass':       {'type': 'block', 'label': 'Trava',    'color': rgb255(85, 170, 85),   'hardness': 1},
    'dirt':        {'type': 'block', 'label': 'Hlina',    'color': rgb255(139, 69, 19),   'hardness': 1},
    'stone':       {'type': 'block', 'label': 'Kamen',    'color': rgb255(128, 128, 128), 'hardness': 3},
    'cobblestone': {'type': 'block', 'label': 'Opuka',    'color': rgb255(80, 80, 80),    'hardness': 4},
    'sand':        {'type': 'block', 'label': 'Pisek',    'color': rgb255(230, 210, 150), 'hardness': 1},
    'wood':        {'type': 'block', 'label': 'Drevo',    'color': rgb255(101, 67, 33),   'hardness': 2},
    'leaves':      {'type': 'block', 'label': 'Listi',    'color': rgb255(34, 120, 34),   'hardness': 1},
    'planks':      {'type': 'block', 'label': 'Prkna',    'color': rgb255(180, 140, 90),  'hardness': 2},
    'water':       {'type': 'block', 'label': 'Voda',     'color': rgb255(60, 110, 220), 'hardness': 999,
                     'mineable': False, 'collidable': False},

    'sword':  {'type': 'weapon', 'label': 'Mec',    'color': rgb255(200, 200, 210), 'damage': 34, 'range': 3.2, 'cooldown': 0.45},
    'axe':    {'type': 'weapon', 'label': 'Sekera', 'color': rgb255(170, 140, 90),  'damage': 22, 'range': 2.8, 'cooldown': 0.55},
    'pistol': {'type': 'weapon', 'label': 'Pistole', 'color': rgb255(45, 45, 50), 'damage': 45, 'range': 18,
               'cooldown': 0.35, 'ranged': True, 'ammo_item': 'ammo'},

    'ammo':  {'type': 'ammo', 'label': 'Naboje', 'color': rgb255(210, 190, 60)},
    'apple': {'type': 'food', 'label': 'Jablko', 'color': rgb255(200, 40, 40), 'hunger_restore': 22, 'heal': 4},

    'torch': {'type': 'furniture', 'label': 'Pochoden', 'color': color.orange},
    'table': {'type': 'furniture', 'label': 'Stul', 'color': rgb255(150, 111, 71)},
    'chair': {'type': 'furniture', 'label': 'Zidle', 'color': rgb255(120, 85, 55)},
    'bed':   {'type': 'furniture', 'label': 'Postel', 'color': color.red},
    'chest': {'type': 'furniture', 'label': 'Truhla', 'color': rgb255(120, 80, 40)},
}


# =====================================================================
# INVENTAR - datova vrstva (funkce nize volaji UI refresh, ktery je
# definovany az v sekci HUD - to je v poradku, Python resi jmena az
# ve chvili volani, ne ve chvili definice funkce).
# =====================================================================
inventory = [None] * INVENTORY_SLOTS
selected_hotbar_index = 0

STACK_LIMIT = 64


def init_inventory():
    global inventory, selected_hotbar_index
    inventory = [None] * INVENTORY_SLOTS
    selected_hotbar_index = 0
    starting_items = [
        ('sword', 1), ('pistol', 1),
        ('grass', 64), ('dirt', 64), ('stone', 64), ('cobblestone', 32),
        ('wood', 32), ('planks', 32),
        ('torch', 16),
        ('ammo', 30), ('apple', 6),
        ('table', 4), ('chair', 4), ('bed', 1), ('chest', 2),
    ]
    for item_id, count in starting_items:
        add_item(item_id, count)
    refresh_hotbar_ui()
    refresh_inventory_ui()


def add_item(item_id, count=1):
    # 1) zkusi doplnit existujici stack
    for slot in inventory:
        if slot and slot['item'] == item_id and slot['count'] < STACK_LIMIT:
            can_add = min(count, STACK_LIMIT - slot['count'])
            slot['count'] += can_add
            count -= can_add
            if count <= 0:
                refresh_hotbar_ui()
                refresh_inventory_ui()
                return True
    # 2) najde prazdny slot
    for i in range(len(inventory)):
        if inventory[i] is None:
            put = min(count, STACK_LIMIT)
            inventory[i] = {'item': item_id, 'count': put}
            count -= put
            if count <= 0:
                refresh_hotbar_ui()
                refresh_inventory_ui()
                return True
    refresh_hotbar_ui()
    refresh_inventory_ui()
    return count <= 0


def get_selected_item():
    return inventory[selected_hotbar_index]


def consume_selected(n=1):
    slot = inventory[selected_hotbar_index]
    if not slot or slot['count'] < n:
        return False
    slot['count'] -= n
    if slot['count'] <= 0:
        inventory[selected_hotbar_index] = None
    refresh_hotbar_ui()
    refresh_inventory_ui()
    return True


def has_item(item_id, count=1):
    total = sum(slot['count'] for slot in inventory if slot and slot['item'] == item_id)
    return total >= count


def remove_item(item_id, count=1):
    remaining = count
    for slot in inventory:
        if slot and slot['item'] == item_id and remaining > 0:
            take = min(remaining, slot['count'])
            slot['count'] -= take
            remaining -= take
    for i in range(len(inventory)):
        if inventory[i] and inventory[i]['count'] <= 0:
            inventory[i] = None
    refresh_hotbar_ui()
    refresh_inventory_ui()
    return remaining <= 0


def select_hotbar(index):
    global selected_hotbar_index
    selected_hotbar_index = index % HOTBAR_SIZE
    refresh_hotbar_ui()


# =====================================================================
# CHUNKOVANI SVETA - kvuli optimalizaci (vzdalene casti sveta se docasne
# vypinaji, coz setri vykon a umoznuje vetsi WORLD_RADIUS bez propadu FPS)
# =====================================================================
CHUNK_SIZE = 8
RENDER_DISTANCE_CHUNKS = 4
CULLING_INTERVAL = 0.35

chunk_voxels = {}      # (cx, cz) -> [Voxel, ...]
chunk_furniture = {}   # (cx, cz) -> [Entity, ...]


def chunk_of(x, z):
    return (math.floor(x / CHUNK_SIZE), math.floor(z / CHUNK_SIZE))


def register_chunk_voxel(voxel, x, z):
    chunk_voxels.setdefault(chunk_of(x, z), []).append(voxel)


def unregister_chunk_voxel(voxel, x, z):
    lst = chunk_voxels.get(chunk_of(x, z))
    if lst and voxel in lst:
        lst.remove(voxel)


def register_chunk_furniture(entity, x, z):
    chunk_furniture.setdefault(chunk_of(x, z), []).append(entity)


def update_chunk_visibility():
    if player is None:
        return
    pcx, pcz = chunk_of(player.x, player.z)
    for (cx, cz), voxel_list in chunk_voxels.items():
        visible = abs(cx - pcx) <= RENDER_DISTANCE_CHUNKS and abs(cz - pcz) <= RENDER_DISTANCE_CHUNKS
        for v in voxel_list:
            if v.enabled != visible:
                v.enabled = visible
    for (cx, cz), flist in chunk_furniture.items():
        visible = abs(cx - pcx) <= RENDER_DISTANCE_CHUNKS and abs(cz - pcz) <= RENDER_DISTANCE_CHUNKS
        for f in flist:
            if f.enabled != visible:
                f.enabled = visible


# --- Trida pro Bloky ---
class Voxel(Button):
    def __init__(self, position=(0, 0, 0), block_type='grass'):
        item_def = ITEMS[block_type]
        base_color = item_def['color']
        tint = random.uniform(0.85, 1.0)
        final_color = color.rgb(base_color.r * tint, base_color.g * tint, base_color.b * tint)

        super().__init__(
            parent=scene,
            position=position,
            model='cube',
            origin_y=0.5,
            texture='white_cube',
            color=final_color,
            scale=1
        )
        self.block_type = block_type
        self.base_render_color = final_color
        self.hardness = item_def.get('hardness', 1)
        self.hits_taken = 0

        if not item_def.get('collidable', True):
            self.collider = None

        pos_tuple = (int(position[0]), int(position[1]), int(position[2]))
        self.grid_pos = pos_tuple
        blocks_data[pos_tuple] = block_type
        world_voxels[pos_tuple] = self
        register_chunk_voxel(self, pos_tuple[0], pos_tuple[2])

    def input(self, key):
        # cely blok obalen try/except, aby jedna nezachycena vyjimka
        # nezastavila dorucovani dalsich udalosti (viz puvodni komentar).
        try:
            if not self.hovered or game_paused or inventory_open:
                return

            if key == 'left mouse down':
                item_def = ITEMS[self.block_type]
                if not item_def.get('mineable', True):
                    return
                if player is not None and distance(player, self) > MINING_RANGE:
                    return

                self.hits_taken += 1
                if self.hits_taken < self.hardness:
                    # blok jeste neni rozbity - vizualne ukaz postup tezby
                    progress = self.hits_taken / self.hardness
                    dim = 1 - 0.35 * progress
                    self.color = color.rgb(
                        self.base_render_color.r * dim,
                        self.base_render_color.g * dim,
                        self.base_render_color.b * dim,
                    )
                    return

                pos_tuple = self.grid_pos
                blocks_data.pop(pos_tuple, None)
                world_voxels.pop(pos_tuple, None)
                unregister_chunk_voxel(self, pos_tuple[0], pos_tuple[2])
                add_item(self.block_type, 1)
                if self.block_type == 'leaves' and random.random() < 0.12:
                    add_item('apple', 1)
                destroy(self)
                return

            if key == 'right mouse down':
                if mouse.normal is None:
                    return
                if player is not None and distance(player, self) > MINING_RANGE:
                    return
                slot = get_selected_item()
                if slot is None:
                    return
                item_id = slot['item']
                item_type = ITEMS[item_id]['type']
                if item_type not in ('block', 'furniture'):
                    return  # zbrane, naboje a jidlo se nedaji stavet

                new_pos = self.position + mouse.normal
                pos_tuple = (int(new_pos.x), int(new_pos.y), int(new_pos.z))
                if pos_tuple in blocks_data or pos_tuple in furniture_data:
                    return

                if item_type == 'block':
                    if len(blocks_data) >= MAX_BLOCKS:
                        print("Limit bloku dosazen, dalsi nelze pridat.")
                        return
                    if not consume_selected(1):
                        return
                    Voxel(position=new_pos, block_type=item_id)
                elif item_type == 'furniture':
                    if not consume_selected(1):
                        return
                    create_furniture(new_pos, item_id)
        except Exception as e:
            print(f"[Voxel.input error - ignorovano, hra pokracuje]: {e}")


# --- Obloha a Hvezdy ---
sky_color_day = color.rgb(135 / 255, 206 / 255, 235 / 255)
sky_color_night = color.rgb(10 / 255, 10 / 255, 25 / 255)

sky = Entity(model='sphere', scale=500, double_sided=True, color=sky_color_day)
stars = []
for _ in range(150):
    star = Entity(
        parent=sky, model='quad',
        scale=random.uniform(0.01, 0.03),
        position=(random.uniform(-1, 1), random.uniform(0.1, 1), random.uniform(-1, 1)),
        color=color.white, billboard=True
    )
    star.position = star.position.normalized() * 490
    stars.append(star)


# =====================================================================
# GENEROVANI SVETA - kopce, biomy, jezero, stromy
# =====================================================================
WATER_LEVEL = -3
LAKE_CENTER_X = WORLD_RADIUS * 0.5
LAKE_CENTER_Z = WORLD_RADIUS * 0.45
LAKE_RADIUS = max(6.0, WORLD_RADIUS * 0.3)
SHORE_WIDTH = 3.0


def height_at(x, z):
    # jednoducha "pseudo-perlin" vlna slozena z par sinusovek,
    # bez potreby externi noise knihovny
    h = math.sin(x * 0.2) * 1.3 + math.cos(z * 0.2) * 1.3
    h += math.sin((x + z) * 0.09) * 1.4
    return int(round(h))


def is_desert(x, z):
    b = math.sin(x * 0.05 + 12.0) * math.cos(z * 0.05 + 7.0)
    return b > 0.32


def lake_distance(x, z):
    dx = x - LAKE_CENTER_X
    dz = z - LAKE_CENTER_Z
    wobble = math.sin(x * 0.4) * 0.8 + math.cos(z * 0.35) * 0.8
    return math.sqrt(dx * dx + dz * dz) + wobble


def is_lake_area(x, z):
    return lake_distance(x, z) < LAKE_RADIUS


def ground_height(x, z):
    # vraci vysku terenu a bere pritom v uvahu plynuly svah k jezeru
    d = lake_distance(x, z)
    if d < LAKE_RADIUS + SHORE_WIDTH:
        t = max(0.0, (d - LAKE_RADIUS) / SHORE_WIDTH)
        base_h = height_at(x, z)
        shore_target = WATER_LEVEL + 1
        return int(round(shore_target + (base_h - shore_target) * t))
    return height_at(x, z)


def place_water_column(x, z):
    Voxel(position=(x, WATER_LEVEL - 2, z), block_type='stone')
    Voxel(position=(x, WATER_LEVEL - 1, z), block_type='sand')
    Voxel(position=(x, WATER_LEVEL, z), block_type='water')


def spawn_tree(x, base_y, z):
    trunk_height = random.randint(3, 5)
    for i in range(trunk_height):
        Voxel(position=(x, base_y + i, z), block_type='wood')

    top = base_y + trunk_height
    for lx in range(-2, 3):
        for lz in range(-2, 3):
            if abs(lx) == 2 and abs(lz) == 2:
                continue
            Voxel(position=(x + lx, top - 1, z + lz), block_type='leaves')
    for lx in range(-1, 2):
        for lz in range(-1, 2):
            Voxel(position=(x + lx, top, z + lz), block_type='leaves')
    Voxel(position=(x, top + 1, z), block_type='leaves')


def generate_terrain():
    clear_world()
    tree_positions = []
    for x in range(-WORLD_RADIUS, WORLD_RADIUS):
        for z in range(-WORLD_RADIUS, WORLD_RADIUS):
            if is_lake_area(x, z):
                place_water_column(x, z)
                continue

            in_shore = lake_distance(x, z) < LAKE_RADIUS + SHORE_WIDTH
            desert = is_desert(x, z)
            h = ground_height(x, z)

            top_block = 'sand' if (desert or in_shore) else 'grass'
            mid_block = 'sand' if (desert or in_shore) else 'dirt'

            Voxel(position=(x, h, z), block_type=top_block)
            Voxel(position=(x, h - 1, z), block_type=mid_block)
            Voxel(position=(x, h - 2, z), block_type='stone')

            if (not desert) and (not in_shore) and abs(x) > 3 and abs(z) > 3 and random.random() < TREE_CHANCE:
                too_close = any((tx - x) ** 2 + (tz - z) ** 2 < 9 for tx, tz in tree_positions)
                if not too_close:
                    tree_positions.append((x, z))
                    spawn_tree(x, h + 1, z)


def random_spawn_point():
    # najde bezpecne misto mimo jezero pro NPC nebo respawn hrace
    for _ in range(20):
        x = random.randint(-WORLD_RADIUS + 4, WORLD_RADIUS - 4)
        z = random.randint(-WORLD_RADIUS + 4, WORLD_RADIUS - 4)
        if not is_lake_area(x, z):
            return x, z, ground_height(x, z) + 1
    return 0, 0, ground_height(0, 0) + 1


# =====================================================================
# NPC - vesnicane a zombici
# =====================================================================
npc_list = []


def distance_xz(a, b):
    dx = a.x - b.x
    dz = a.z - b.z
    return math.sqrt(dx * dx + dz * dz)


class NPC(Entity):
    def __init__(self, position, npc_type='villager'):
        hostile = (npc_type == 'zombie')
        body_color = rgb255(70, 140, 70) if hostile else rgb255(210, 180, 140)

        super().__init__(
            parent=scene,
            position=position,
            model='cube',
            origin_y=-0.5,
            scale=(0.6, 1.4, 0.6),
            color=body_color,
            collider='box'
        )
        self.base_color = body_color
        self.npc_type = npc_type
        self.hostile = hostile
        self.max_health = 120 if hostile else 40
        self.health = self.max_health
        self.speed = 2.4 if hostile else 1.1
        self.wander_target = None
        self.attack_cooldown = 0.0
        self.flash_timer = 0.0

        head_color = rgb255(90, 160, 90) if hostile else rgb255(230, 200, 170)
        self.head = Entity(parent=self, model='cube', color=head_color, scale=(0.9, 0.7, 0.9), y=0.85)

        label = 'Zombie' if hostile else 'Vesnican'
        self.name_tag = Text(parent=self, text=label, y=1.15, scale=4, color=color.white, billboard=True)

        npc_list.append(self)

    def update(self):
        if frozen():
            return
        try:
            if self.attack_cooldown > 0:
                self.attack_cooldown -= time.dt
            if self.flash_timer > 0:
                self.flash_timer -= time.dt
                if self.flash_timer <= 0:
                    self.color = self.base_color

            if player is None:
                return

            if self.hostile:
                # v noci zombici vidi hrace z daleka, ve dne jsou opatrnejsi
                aggro_range = ZOMBIE_AGGRO_RANGE if light_blend > 0.35 else ZOMBIE_AGGRO_RANGE * 1.8
                if distance_xz(self.position, player.position) < aggro_range:
                    direction = Vec3(player.x - self.x, 0, player.z - self.z)
                    if direction.length() > 0.05:
                        direction = direction.normalized()
                        self.position += direction * self.speed * time.dt
                        self.rotation_y = math.degrees(math.atan2(direction.x, direction.z))
                    if distance_xz(self.position, player.position) < 1.6 and self.attack_cooldown <= 0:
                        damage_player(8)
                        self.attack_cooldown = 1.1
                else:
                    self._wander(0.5)
            else:
                # vesnicane utikaji, kdyz je poblizu zombie
                nearest_zombie = None
                nearest_dist = 999.0
                for other in npc_list:
                    if other.hostile:
                        d = distance_xz(self.position, other.position)
                        if d < nearest_dist:
                            nearest_dist = d
                            nearest_zombie = other

                if nearest_zombie is not None and nearest_dist < 6:
                    direction = Vec3(self.x - nearest_zombie.x, 0, self.z - nearest_zombie.z)
                    if direction.length() > 0.05:
                        direction = direction.normalized()
                        self.position += direction * (self.speed * 2.2) * time.dt
                        self.rotation_y = math.degrees(math.atan2(direction.x, direction.z))
                    self.wander_target = None
                else:
                    self._wander(0.5)
        except Exception as e:
            print(f"[NPC.update error - ignorovano]: {e}")

    def _wander(self, speed_mult):
        if self.wander_target is None or distance_xz(self.position, self.wander_target) < 0.4:
            self.wander_target = Vec3(
                self.x + random.uniform(-4, 4),
                self.y,
                self.z + random.uniform(-4, 4)
            )
        direction = Vec3(self.wander_target.x - self.x, 0, self.wander_target.z - self.z)
        if direction.length() > 0.05:
            direction = direction.normalized()
            self.position += direction * (self.speed * speed_mult) * time.dt
            self.rotation_y = math.degrees(math.atan2(direction.x, direction.z))

    def take_damage(self, amount):
        self.health -= amount
        self.color = color.red
        self.flash_timer = 0.15
        if self.health <= 0:
            self.die()

    def die(self):
        if self in npc_list:
            npc_list.remove(self)
        destroy(self)


def spawn_npcs():
    for npc in list(npc_list):
        npc.die()
    for _ in range(8):
        x, z, h = random_spawn_point()
        NPC(position=(x, h, z), npc_type='villager')
    for _ in range(5):
        x, z, h = random_spawn_point()
        NPC(position=(x, h, z), npc_type='zombie')


zombie_spawn_timer = 0.0
ZOMBIE_SPAWN_INTERVAL = 14.0
MAX_ZOMBIES = 10


def maybe_spawn_night_zombie():
    # v noci se obcas zrodi dalsi zombie (do limitu MAX_ZOMBIES) - hra tak
    # ma jasnou noc/den dynamiku obtiznosti
    global zombie_spawn_timer
    zombie_spawn_timer += time.dt
    if zombie_spawn_timer < ZOMBIE_SPAWN_INTERVAL:
        return
    zombie_spawn_timer = 0.0

    if light_blend > 0.35 or player is None:
        return

    current_zombies = sum(1 for n in npc_list if n.hostile)
    if current_zombies >= MAX_ZOMBIES:
        return

    for _ in range(10):
        angle = random.uniform(0, math.tau)
        spawn_dist = random.uniform(12, max(13, WORLD_RADIUS - 2))
        x = int(player.x + math.cos(angle) * spawn_dist)
        z = int(player.z + math.sin(angle) * spawn_dist)
        x = max(-WORLD_RADIUS + 1, min(WORLD_RADIUS - 1, x))
        z = max(-WORLD_RADIUS + 1, min(WORLD_RADIUS - 1, z))
        if is_lake_area(x, z):
            continue
        h = ground_height(x, z) + 1
        NPC(position=(x, h, z), npc_type='zombie')
        return


# =====================================================================
# NABYTEK
# =====================================================================
furniture_list = []
furniture_data = {}


def create_furniture(position, ftype):
    if isinstance(position, (tuple, list)):
        px, py, pz = position[0], position[1], position[2]
    else:
        px, py, pz = position.x, position.y, position.z

    pos_tuple = (int(round(px)), int(round(py)), int(round(pz)))
    entity = Entity(parent=scene, position=(px, py, pz), collider='box')

    try:
        if ftype == 'torch':
            entity.collider = None
            Entity(parent=entity, model='cube', scale=(0.1, 0.5, 0.1), y=0.25, color=rgb255(92, 64, 32))
            Entity(parent=entity, model='cube', scale=(0.16, 0.16, 0.16), y=0.55, color=color.orange)
            try:
                PointLight(parent=entity, y=0.6, color=color.rgba(1, 0.78, 0.47, 1))
            except Exception as e:
                print(f"[torch light error - ignorovano]: {e}")
        elif ftype == 'table':
            Entity(parent=entity, model='cube', scale=(1, 0.12, 1), y=0.55, color=rgb255(150, 111, 71))
            for dx, dz in ((-0.4, -0.4), (0.4, -0.4), (-0.4, 0.4), (0.4, 0.4)):
                Entity(parent=entity, model='cube', scale=(0.1, 1, 0.1), x=dx, z=dz, y=0, color=rgb255(120, 85, 55))
        elif ftype == 'chair':
            Entity(parent=entity, model='cube', scale=(0.6, 0.1, 0.6), y=0.35, color=rgb255(120, 85, 55))
            Entity(parent=entity, model='cube', scale=(0.6, 0.6, 0.1), y=0.65, z=-0.28, color=rgb255(120, 85, 55))
            for dx, dz in ((-0.25, -0.25), (0.25, -0.25), (-0.25, 0.25), (0.25, 0.25)):
                Entity(parent=entity, model='cube', scale=(0.08, 0.7, 0.08), x=dx, z=dz, y=0, color=rgb255(100, 70, 45))
        elif ftype == 'bed':
            entity.collider = None
            Entity(parent=entity, model='cube', scale=(1, 0.2, 2), y=0.1, color=color.red)
            Entity(parent=entity, model='cube', scale=(1, 0.3, 0.3), y=0.3, z=-0.85, color=color.white)
        elif ftype == 'chest':
            Entity(parent=entity, model='cube', scale=(0.8, 0.6, 0.6), y=0.3, color=rgb255(120, 80, 40))
            Entity(parent=entity, model='cube', scale=(0.85, 0.1, 0.65), y=0.62, color=rgb255(90, 60, 30))
    except Exception as e:
        print(f"[create_furniture error - ignorovano]: {e}")

    furniture_list.append(entity)
    furniture_data[pos_tuple] = ftype
    register_chunk_furniture(entity, pos_tuple[0], pos_tuple[2])
    return entity


# =====================================================================
# ZDRAVI A HLAD HRACE
# =====================================================================
player_max_health = 100
player_health = 100
regen_accumulator = 0.0

player_max_hunger = 100
player_hunger = 100
hunger_accumulator = 0.0
starve_accumulator = 0.0
HUNGER_DRAIN_INTERVAL = 6.0    # kazdych X sekund klesne hlad o 1
STARVE_DAMAGE_INTERVAL = 3.0   # kazdych X sekund hladoveni ubere zdravi


def damage_player(amount):
    global player_health
    if player is None or player_health <= 0:
        return
    player_health = max(0, player_health - amount)
    update_health_ui()
    flash_damage_overlay()
    if player_health <= 0:
        player_die()


def flash_damage_overlay():
    try:
        damage_overlay.color = color.rgba(1, 0, 0, 0.35)
        invoke(setattr, damage_overlay, 'color', color.rgba(1, 0, 0, 0), delay=0.2)
    except Exception as e:
        print(f"[flash_damage_overlay error - ignorovano]: {e}")


def player_die():
    global game_paused
    game_paused = True
    camera.world_parent = scene
    player.disable()
    mouse.locked = False
    hud_ui.disable()
    inventory_ui.disable()
    hand_pivot.enabled = False
    death_ui.enable()
    reset_stuck_movement_keys()


def respawn_player():
    global player_health, player_hunger, game_paused
    player_health = player_max_health
    player_hunger = player_max_hunger
    update_health_ui()
    update_hunger_ui()
    death_ui.disable()
    game_paused = False
    spawn_y = ground_height(0, 0) + 3
    player.position = (0, spawn_y, 0)
    player.enable()
    camera.parent = player.camera_pivot
    camera.position = (0, 0, 0)
    camera.rotation = (0, 0, 0)
    hand_pivot.enabled = True
    mouse.locked = True
    hud_ui.enable()


def try_eat_selected():
    global player_hunger, player_health
    slot = get_selected_item()
    if not slot:
        return
    item_def = ITEMS[slot['item']]
    if item_def.get('type') != 'food':
        return
    consume_selected(1)
    player_hunger = min(player_max_hunger, player_hunger + item_def.get('hunger_restore', 20))
    heal = item_def.get('heal', 0)
    if heal:
        player_health = min(player_max_health, player_health + heal)
        update_health_ui()
    update_hunger_ui()


# =====================================================================
# ZBRANE - cooldowny, strelba na dalku, zasahy
# =====================================================================
weapon_cooldowns = {}  # item_id -> zbyvajici cas do dalsiho utoku


def tick_weapon_cooldowns():
    for item_id in list(weapon_cooldowns.keys()):
        weapon_cooldowns[item_id] -= time.dt
        if weapon_cooldowns[item_id] <= 0:
            del weapon_cooldowns[item_id]


def spawn_hit_marker():
    try:
        crosshair.color = color.red
        invoke(setattr, crosshair, 'color', color.rgba(1, 1, 1, 0.8), delay=0.12)
    except Exception as e:
        print(f"[spawn_hit_marker error - ignorovano]: {e}")


def show_muzzle_flash():
    try:
        if hand_muzzle_flash is not None:
            hand_muzzle_flash.enabled = True
            invoke(setattr, hand_muzzle_flash, 'enabled', False, delay=0.05)
    except Exception as e:
        print(f"[show_muzzle_flash error - ignorovano]: {e}")


def fire_ranged_weapon(item_id, item_def):
    ammo_item = item_def.get('ammo_item')
    if ammo_item and not has_item(ammo_item, 1):
        print("Dosla municie!")
        return
    if ammo_item:
        remove_item(ammo_item, 1)

    origin = camera.world_position
    direction = camera.forward
    hit_info = raycast(origin, direction, distance=item_def['range'], ignore=[player], debug=False)
    show_muzzle_flash()
    if hit_info.hit and isinstance(hit_info.entity, NPC):
        hit_info.entity.take_damage(item_def['damage'])
        spawn_hit_marker()


def handle_weapon_attack(item_id, item_def):
    if weapon_cooldowns.get(item_id, 0) > 0:
        return
    weapon_cooldowns[item_id] = item_def.get('cooldown', 0.5)

    if item_def.get('ranged'):
        fire_ranged_weapon(item_id, item_def)
    else:
        target = mouse.hovered_entity
        if isinstance(target, NPC) and distance(player, target) <= item_def['range']:
            target.take_damage(item_def['damage'])
            spawn_hit_marker()


# =====================================================================
# HERNI SMYCKA
# =====================================================================
def frozen():
    return game_paused or inventory_open


sky_update_timer = 0.0
SKY_UPDATE_INTERVAL = 0.1
culling_timer = 0.0


def update():
    global day_time, light_blend, regen_accumulator, player_health
    global sky_update_timer, culling_timer
    global hunger_accumulator, starve_accumulator, player_hunger

    if player is None or frozen():
        return

    day_time += time.dt * 0.1
    light_level = math.sin(day_time)
    light_blend = (light_level + 1) / 2

    # obloha a hvezdy se prebarvuji jen 10x za sekundu misto kazdy snimek
    sky_update_timer += time.dt
    if sky_update_timer >= SKY_UPDATE_INTERVAL:
        sky_update_timer = 0.0
        sky.color = lerp(sky_color_night, sky_color_day, light_blend)
        for star in stars:
            star.color = color.rgba(1, 1, 1, 1 - light_blend)

    tick_weapon_cooldowns()
    maybe_spawn_night_zombie()

    # regenerace zdravi - jen pokud ma hrac dost jidla v zaludku
    if player_health > 0 and player_health < player_max_health and player_hunger > 20:
        regen_accumulator += time.dt
        if regen_accumulator >= 4.0:
            regen_accumulator = 0.0
            player_health = min(player_max_health, player_health + 4)
            update_health_ui()

    # hlad postupne klesa
    hunger_accumulator += time.dt
    if hunger_accumulator >= HUNGER_DRAIN_INTERVAL:
        hunger_accumulator = 0.0
        if player_hunger > 0:
            player_hunger = max(0, player_hunger - 1)
            update_hunger_ui()

    # hladoveni postupne ubira zdravi
    if player_hunger <= 0:
        starve_accumulator += time.dt
        if starve_accumulator >= STARVE_DAMAGE_INTERVAL:
            starve_accumulator = 0.0
            damage_player(3)
    else:
        starve_accumulator = 0.0

    # culling vzdalenych chunku - jen par krat za sekundu
    culling_timer += time.dt
    if culling_timer >= CULLING_INTERVAL:
        culling_timer = 0.0
        update_chunk_visibility()


def reset_stuck_movement_keys():
    for k in ('w', 'a', 's', 'd', 'space', 'shift'):
        held_keys[k] = 0


def input(key):
    try:
        if key == 'escape':
            if inventory_open:
                toggle_inventory()
            elif player is not None:
                if not game_paused:
                    pause_game()
                else:
                    resume_game()
            return

        if key in ('tab', 'e') and player is not None and not game_paused:
            toggle_inventory()
            return

        if player is None or frozen():
            return

        if key in ('1', '2', '3', '4', '5', '6', '7', '8', '9'):
            select_hotbar(int(key) - 1)

        if key == 'scroll up':
            select_hotbar((selected_hotbar_index - 1) % HOTBAR_SIZE)
        elif key == 'scroll down':
            select_hotbar((selected_hotbar_index + 1) % HOTBAR_SIZE)

        if key == 'f':
            try_eat_selected()

        if key == 'left mouse down':
            slot = get_selected_item()
            if slot:
                item_def = ITEMS[slot['item']]
                if item_def['type'] == 'weapon':
                    handle_weapon_attack(slot['item'], item_def)

        for arrow_name, wasd_key in ARROW_TO_WASD.items():
            if key == f'{arrow_name} down':
                held_keys[wasd_key] = 1
            elif key == f'{arrow_name} up':
                held_keys[wasd_key] = 0
    except Exception as e:
        print(f"[input error - ignorovano, hra pokracuje]: {e}")


def pause_game():
    global game_paused
    game_paused = True
    camera.world_parent = scene
    player.disable()
    mouse.locked = False
    hud_ui.disable()
    inventory_ui.disable()
    hand_pivot.enabled = False
    menu_ui.enable()
    reset_stuck_movement_keys()


def resume_game():
    global game_paused
    game_paused = False
    player.enable()
    camera.parent = player.camera_pivot
    camera.position = (0, 0, 0)
    camera.rotation = (0, 0, 0)
    mouse.locked = True
    menu_ui.disable()
    hud_ui.enable()
    hand_pivot.enabled = True


def toggle_inventory():
    global inventory_open
    inventory_open = not inventory_open
    if inventory_open:
        camera.world_parent = scene
        player.disable()
        mouse.locked = False
        inventory_ui.enable()
        hand_pivot.enabled = False
        refresh_inventory_ui()
    else:
        inventory_ui.disable()
        player.enable()
        camera.parent = player.camera_pivot
        camera.position = (0, 0, 0)
        camera.rotation = (0, 0, 0)
        mouse.locked = True
        hand_pivot.enabled = True
        reset_stuck_movement_keys()


# =====================================================================
# SPRAVA SVETA (uloziste / nacitani)
# =====================================================================
def clear_world():
    for v in list(world_voxels.values()):
        destroy(v)
    blocks_data.clear()
    world_voxels.clear()
    chunk_voxels.clear()

    for f in list(furniture_list):
        destroy(f)
    furniture_list.clear()
    furniture_data.clear()
    chunk_furniture.clear()

    for npc in list(npc_list):
        destroy(npc)
    npc_list.clear()


def save_game():
    save_dict = {
        'blocks': {f"{k[0]},{k[1]},{k[2]}": v for k, v in blocks_data.items()},
        'furniture': {f"{k[0]},{k[1]},{k[2]}": v for k, v in furniture_data.items()},
        'inventory': inventory,
        'health': player_health,
        'hunger': player_hunger,
    }
    with open("savegame.json", "w", encoding="utf-8") as f:
        json.dump(save_dict, f)
    print("Hra ulozena!")


def load_game():
    global inventory, selected_hotbar_index

    if not os.path.exists("savegame.json"):
        print("Zadna ulozena hra nenalezena!")
        return

    clear_world()
    with open("savegame.json", "r", encoding="utf-8") as f:
        save_dict = json.load(f)

    for pos_str, block_type in save_dict.get('blocks', {}).items():
        x, y, z = map(int, pos_str.split(","))
        Voxel(position=(x, y, z), block_type=block_type)

    for pos_str, ftype in save_dict.get('furniture', {}).items():
        x, y, z = map(int, pos_str.split(","))
        create_furniture((x, y, z), ftype)

    loaded_inventory = save_dict.get('inventory')
    if loaded_inventory:
        inventory = loaded_inventory
        selected_hotbar_index = 0
    else:
        init_inventory()

    loaded_health = save_dict.get('health', player_max_health)
    loaded_hunger = save_dict.get('hunger', player_max_hunger)

    spawn_npcs()
    start_game(is_new=False, loaded_health=loaded_health, loaded_hunger=loaded_hunger)


def start_game(is_new=True, loaded_health=None, loaded_hunger=None):
    global player, game_paused, player_health, player_hunger
    game_paused = False
    menu_ui.disable()
    death_ui.disable()
    hud_ui.enable()
    hand_pivot.enabled = True

    if is_new:
        generate_terrain()
        init_inventory()
        spawn_npcs()
        player_health = player_max_health
        player_hunger = player_max_hunger
    else:
        player_health = loaded_health if loaded_health is not None else player_max_health
        player_hunger = loaded_hunger if loaded_hunger is not None else player_max_hunger

    update_health_ui()
    update_hunger_ui()
    refresh_hotbar_ui()
    refresh_inventory_ui()

    spawn_y = ground_height(0, 0) + 3

    if not player:
        player = FirstPersonController(position=(0, spawn_y, 0), speed=8)
    else:
        player.position = (0, spawn_y, 0)
        player.enable()
        camera.parent = player.camera_pivot
        camera.position = (0, 0, 0)
        camera.rotation = (0, 0, 0)

    mouse.locked = True


# --- Hlavni Menu ---
menu_ui = Entity(parent=camera.ui)
bg = Entity(parent=menu_ui, model='quad', scale=(2, 2), color=color.rgba(0, 0, 0, 0.8))
title_panel = Entity(parent=menu_ui, model='quad', scale=(0.7, 0.15), y=0.32, color=color.rgba(0.1, 0.1, 0.1, 0.9))
title = Text(text="MINECRAFT LITE", parent=title_panel, y=0.15, x=-0.25, scale=2.2, color=color.gold)
subtitle = Text(text="Big World Update - Vylepsena verze", parent=title_panel, y=-0.2, x=-0.24, scale=0.85, color=color.light_gray)

btn_style = {'parent': menu_ui, 'scale': (0.4, 0.07), 'color': color.azure}
btn_play = Button(text="Hrat (Novy svet)", y=0.13, **btn_style, on_click=lambda: start_game(True))
btn_load = Button(text="Nacist ulozenou hru", y=0.05, **btn_style, on_click=load_game)
btn_save = Button(text="Ulozit hru", y=-0.03, **btn_style, on_click=save_game)
btn_resume = Button(text="Pokracovat", y=-0.11, **btn_style, on_click=resume_game)
btn_quit = Button(text="Konec", y=-0.19, color=color.red, parent=menu_ui, scale=(0.4, 0.07), on_click=application.quit)

controls_text = Text(
    text=("WASD/sipky: pohyb | LMB: tezit / utocit | RMB: stavet\n"
          "1-9 nebo kolecko: vyber predmetu | F: snist jidlo | TAB/E: inventar | ESC: pauza\n"
          "Pistole potrebuje naboje z batohu, mec a sekera utoci jen na blizko"),
    parent=menu_ui, y=-0.34, x=-0.44, scale=0.62, color=color.light_gray
)

# --- In-Game HUD ---
hud_ui = Entity(parent=camera.ui, enabled=False)
crosshair = Text(text="+", parent=hud_ui, y=0.01, x=-0.005, scale=2, color=color.rgba(1, 1, 1, 0.8))

damage_overlay = Entity(parent=hud_ui, model='quad', scale=(2, 2), color=color.rgba(1, 0, 0, 0), z=1)

# Zdravi (lista)
HEALTH_BAR_X = -0.75
HEALTH_BAR_Y = 0.45
HEALTH_BAR_WIDTH = 0.3
health_bar_bg = Entity(parent=hud_ui, model='quad', scale=(HEALTH_BAR_WIDTH, 0.035),
                        x=HEALTH_BAR_X, y=HEALTH_BAR_Y, color=color.rgba(0, 0, 0, 0.6))
health_bar_fg = Entity(parent=hud_ui, model='quad', scale=(HEALTH_BAR_WIDTH, 0.035),
                        x=HEALTH_BAR_X - HEALTH_BAR_WIDTH / 2, y=HEALTH_BAR_Y,
                        color=color.red, origin_x=-0.5)
health_text = Text(parent=hud_ui, text='100/100', x=HEALTH_BAR_X - 0.02, y=HEALTH_BAR_Y + 0.045,
                    scale=1, color=color.white)


def update_health_ui():
    frac = max(0, player_health) / player_max_health
    health_bar_fg.scale_x = HEALTH_BAR_WIDTH * frac
    health_text.text = f"{max(0, player_health)}/{player_max_health}"


# Hlad (lista pod zdravim)
HUNGER_BAR_X = HEALTH_BAR_X
HUNGER_BAR_Y = HEALTH_BAR_Y - 0.06
hunger_bar_bg = Entity(parent=hud_ui, model='quad', scale=(HEALTH_BAR_WIDTH, 0.035),
                        x=HUNGER_BAR_X, y=HUNGER_BAR_Y, color=color.rgba(0, 0, 0, 0.6))
hunger_bar_fg = Entity(parent=hud_ui, model='quad', scale=(HEALTH_BAR_WIDTH, 0.035),
                        x=HUNGER_BAR_X - HEALTH_BAR_WIDTH / 2, y=HUNGER_BAR_Y,
                        color=color.orange, origin_x=-0.5)
hunger_text = Text(parent=hud_ui, text='100/100', x=HUNGER_BAR_X - 0.02, y=HUNGER_BAR_Y - 0.045,
                    scale=1, color=color.white)


def update_hunger_ui():
    frac = max(0, player_hunger) / player_max_hunger
    hunger_bar_fg.scale_x = HEALTH_BAR_WIDTH * frac
    hunger_text.text = f"{max(0, player_hunger)}/{player_max_hunger}"


# Hotbar
hotbar_panel = Entity(parent=hud_ui, model='quad', scale=(0.06 * HOTBAR_SIZE + 0.02, 0.08), y=-0.45,
                       color=color.rgba(0, 0, 0, 0.5))
hotbar_slots_ui = []
selected_item_text = Text(parent=hud_ui, text='', y=-0.38, x=-0.06, scale=1.1, color=color.white)

for i in range(HOTBAR_SIZE):
    slot_x = -((HOTBAR_SIZE - 1) * 0.06) / 2 + i * 0.06
    slot_bg = Entity(parent=hud_ui, model='quad', scale=(0.056, 0.056), x=slot_x, y=-0.45,
                      color=color.rgba(1, 1, 1, 0.12))
    slot_border = Entity(parent=hud_ui, model='quad', scale=(0.062, 0.062), x=slot_x, y=-0.45,
                          color=color.rgba(0, 0, 0, 0), z=-0.01)
    slot_label = Text(parent=hud_ui, text='', x=slot_x - 0.022, y=-0.442, scale=0.55, color=color.white)
    slot_count = Text(parent=hud_ui, text='', x=slot_x + 0.008, y=-0.468, scale=0.55, color=color.yellow)
    hotbar_slots_ui.append({'bg': slot_bg, 'border': slot_border, 'label': slot_label, 'count': slot_count})


def refresh_hotbar_ui():
    for i in range(HOTBAR_SIZE):
        slot = inventory[i]
        ui = hotbar_slots_ui[i]
        if slot:
            item_def = ITEMS[slot['item']]
            ui['bg'].color = item_def['color']
            ui['label'].text = item_def['label'][:3]
            ui['count'].text = str(slot['count']) if slot['count'] > 1 else ''
        else:
            ui['bg'].color = color.rgba(1, 1, 1, 0.12)
            ui['label'].text = ''
            ui['count'].text = ''
        ui['border'].color = color.rgba(1, 1, 0.4, 0.9) if i == selected_hotbar_index else color.rgba(0, 0, 0, 0)

    sel = get_selected_item()
    selected_item_text.text = ITEMS[sel['item']]['label'] if sel else ''
    refresh_hand_item()


# --- Prvoosobni ruka hrace (view-model) - drzi aktualne vybrany predmet,
# stejne jako je videt ruka v pravem dolnim rohu na referencnim screenshotu ---
hand_pivot = Entity(parent=camera, position=(0.42, -0.34, 0.55), rotation=(8, -18, 0), enabled=False)
hand_arm = Entity(parent=hand_pivot, model='cube', color=rgb255(224, 172, 128),
                   scale=(0.13, 0.4, 0.13), origin_y=0.5, rotation=(0, 0, 12))
hand_item_slot = Entity(parent=hand_pivot, position=(0.02, 0.36, 0.04))
hand_muzzle_flash = Entity(parent=hand_item_slot, model='quad', color=color.yellow,
                            scale=0.28, position=(0, 0, 0.7), enabled=False, billboard=True)

current_hand_item_entity = None


def refresh_hand_item():
    global current_hand_item_entity
    if current_hand_item_entity is not None:
        destroy(current_hand_item_entity)
        current_hand_item_entity = None

    slot = get_selected_item()
    if not slot:
        return
    item_def = ITEMS[slot['item']]
    item_type = item_def.get('type')

    if item_type == 'weapon':
        if item_def.get('ranged'):
            current_hand_item_entity = Entity(parent=hand_item_slot, model='cube',
                                               color=item_def['color'], scale=(0.5, 0.35, 1.0))
        else:
            current_hand_item_entity = Entity(parent=hand_item_slot, model='cube',
                                               color=item_def['color'], scale=(0.22, 0.22, 1.2))
    elif item_type in ('block', 'furniture'):
        current_hand_item_entity = Entity(parent=hand_item_slot, model='cube',
                                           color=item_def['color'], scale=0.35)


# --- Plny inventar (TAB / E) ---
inventory_ui = Entity(parent=camera.ui, enabled=False)
inv_bg = Entity(parent=inventory_ui, model='quad', scale=(0.55, 0.42), color=color.rgba(0, 0, 0, 0.85))
inv_title = Text(text='INVENTAR', parent=inventory_ui, y=0.17, x=-0.09, scale=1.3, color=color.white)

EXTRA_SLOTS = INVENTORY_SLOTS - HOTBAR_SIZE
INV_COLS = 6
inventory_grid_ui = []

for i in range(EXTRA_SLOTS):
    col = i % INV_COLS
    row = i // INV_COLS
    sx = -0.15 + col * 0.06
    sy = 0.08 - row * 0.06
    slot_bg = Entity(parent=inventory_ui, model='quad', scale=(0.056, 0.056), x=sx, y=sy,
                      color=color.rgba(1, 1, 1, 0.12))
    slot_label = Text(parent=inventory_ui, text='', x=sx - 0.022, y=sy + 0.022, scale=0.5, color=color.white)
    slot_count = Text(parent=inventory_ui, text='', x=sx + 0.008, y=sy - 0.022, scale=0.5, color=color.yellow)
    inventory_grid_ui.append({'bg': slot_bg, 'label': slot_label, 'count': slot_count})

inv_hint = Text(text='Zavrit: TAB / E / ESC', parent=inventory_ui, y=-0.17, x=-0.09, scale=0.8, color=color.light_gray)


def refresh_inventory_ui():
    for i in range(EXTRA_SLOTS):
        slot = inventory[HOTBAR_SIZE + i]
        ui = inventory_grid_ui[i]
        if slot:
            item_def = ITEMS[slot['item']]
            ui['bg'].color = item_def['color']
            ui['label'].text = item_def['label'][:3]
            ui['count'].text = str(slot['count']) if slot['count'] > 1 else ''
        else:
            ui['bg'].color = color.rgba(1, 1, 1, 0.12)
            ui['label'].text = ''
            ui['count'].text = ''


# --- Obrazovka umrti ---
death_ui = Entity(parent=camera.ui, enabled=False)
death_bg = Entity(parent=death_ui, model='quad', scale=(2, 2), color=color.rgba(0.4, 0, 0, 0.85))
death_title = Text(text='ZEMREL JSI', parent=death_ui, y=0.1, x=-0.18, scale=2.5, color=color.white)
death_btn = Button(text='Respawnout', parent=death_ui, scale=(0.3, 0.07), y=-0.05, color=color.azure,
                    on_click=respawn_player)

app.run()
