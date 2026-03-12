# CULTRA — top-down shooter inspired by Hotline Miami
# Original code by Callum Gillies  |  Refactored & extended 2026

import pygame, os, sys, random, time, math, collections
from pygame.locals import *

# ── Constants ──────────────────────────────────────────────────────────────────
NATX, NATY         = 1920, 1080
WINDOWWIDTH        = 1600
WINDOWHEIGHT       = 900
XRATIO             = WINDOWWIDTH  / NATX
YRATIO             = WINDOWHEIGHT / NATY
NODEDISTANCE       = 90
FRAMERATE          = 60

BLACK  = (  0,   0,   0)
WHITE  = (255, 255, 255)
RED    = (255,   0,   0)
GREEN  = (  0, 255,   0)
BLUE   = (  0,   0, 255)
YELLOW = (255, 255,   0)

FILEPATH = os.path.dirname(os.path.abspath(__file__))


# ── Path & asset helpers ───────────────────────────────────────────────────────
def p(*rel_parts):
    """Absolute path relative to the game directory (forward-slash safe)."""
    parts = []
    for part in rel_parts:
        parts.extend(part.replace("\\", "/").split("/"))
    return os.path.join(FILEPATH, *parts)


_img_cache = {}
_fnt_cache = {}

def load_img(path):
    """Load an image once, cache and return the surface."""
    if not os.path.isabs(path):
        path = p(path)
    if path not in _img_cache:
        _img_cache[path] = pygame.image.load(path).convert_alpha()
    return _img_cache[path]

def get_font(size):
    """Return a cached Font at the given size."""
    if size not in _fnt_cache:
        _fnt_cache[size] = pygame.font.Font(p("joystix monospace.ttf"), size)
    return _fnt_cache[size]

def blit_text(surf, text, size, colour, pos, anchor="center", bg=None):
    font  = get_font(size)
    img   = font.render(text, True, colour, bg)
    rect  = img.get_rect()
    setattr(rect, anchor, pos)
    if bg:
        pygame.draw.rect(surf, bg, rect)
    surf.blit(img, rect)
    return rect

def terminate():
    pygame.quit()
    sys.exit()


# ── Geometry ───────────────────────────────────────────────────────────────────
def _seg_intersects(ax1, ay1, ax2, ay2, bx1, by1, bx2, by2):
    d = (by2-by1)*(ax2-ax1) - (bx2-bx1)*(ay2-ay1)
    if not d:
        return False
    uA = ((bx2-bx1)*(ay1-by1) - (by2-by1)*(ax1-bx1)) / d
    uB = ((ax2-ax1)*(ay1-by1) - (ay2-ay1)*(ax1-bx1)) / d
    return 0 <= uA <= 1 and 0 <= uB <= 1

def rect_blocks_line(rect, lx1, ly1, lx2, ly2):
    tlx,tly   = rect.topleft
    blx,bly   = rect.bottomleft
    trx,try_  = rect.topright
    brx,bry   = rect.bottomright
    return (_seg_intersects(lx1,ly1,lx2,ly2, trx,try_,tlx,tly ) or
            _seg_intersects(lx1,ly1,lx2,ly2, tlx,tly ,blx,bly ) or
            _seg_intersects(lx1,ly1,lx2,ly2, trx,try_,brx,bry ) or
            _seg_intersects(lx1,ly1,lx2,ly2, blx,bly ,brx,bry ))

def angle_wrap(a):
    """Normalise an angle to [-180, 180]."""
    while a >  180: a -= 360
    while a < -180: a += 360
    return a

def angle_flip(a):
    """Return the equivalent angle with the opposite sign."""
    if a > 0: return a - 360
    if a < 0: return a + 360
    return 0


# ── Pathfinding ────────────────────────────────────────────────────────────────
def make_graph(nodes, obstacles):
    """Build an adjacency list for BFS; only connect nodes with clear line-of-sight."""
    graph = {n: [] for n in nodes}
    for node in nodes:
        for other in nodes:
            if node is other:
                continue
            if math.hypot(node[0]-other[0], node[1]-other[1]) > NODEDISTANCE * 1.5:
                continue
            if not any(rect_blocks_line(o.rect, node[0], node[1], other[0], other[1])
                       for o in obstacles):
                graph[node].append(other)
    return graph

def find_path(graph, start, goal):
    """BFS shortest path; returns list of nodes or None."""
    if start not in graph or goal not in graph:
        return None
    if start == goal:
        return [start]
    seen  = set()
    queue = collections.deque([[start]])
    while queue:
        path = queue.popleft()
        node = path[-1]
        if node in seen:
            continue
        seen.add(node)
        for nb in graph.get(node, []):
            new_path = path + [nb]
            if nb == goal:
                return new_path
            queue.append(new_path)
    return None


# ── Weapon attribute snapshot (replaces repeated 20-field copy-paste) ──────────
_WEAPON_ATTRS = [
    'playerimages','enemyimages','image','rect','images',
    'shootdelay','wait','bullets','walkspeed','accuracy',
    'bulletspeed','bulletsize','bulletgroup','ammo','attacking',
    'name','sfx','enemytype','groundtype','groundloc','groundrect',
]

def _snapshot(weapon):
    return {a: getattr(weapon, a) for a in _WEAPON_ATTRS}

def _restore_snapshot(weapon, snap, *, player_side=None):
    for a in _WEAPON_ATTRS:
        setattr(weapon, a, snap[a])
    weapon.images = weapon.playerimages
    if player_side is True:
        weapon.enemytype = False
        weapon.groundtype = False
    elif player_side is False:
        weapon.enemytype = True
        weapon.groundtype = True


# ── Player ─────────────────────────────────────────────────────────────────────
class Player(pygame.sprite.Sprite):
    def __init__(self, weapon):
        super().__init__()
        self.weapon    = weapon
        self.rotate    = weapon.images[0]
        self.image     = pygame.transform.scale(self.rotate, (int(110*XRATIO), int(110*YRATIO)))
        self.rect      = self.image.get_rect()
        self.moveLeft  = self.moveRight = self.moveUp = self.moveDown = False
        self.movespeed = weapon.walkspeed
        self.acel      = 0
        self.count     = 32
        self.closest   = ()
        self.dead      = False

    def update(self, angle, obstas, graph):
        prev_left = self.rect.left
        prev_top  = self.rect.top
        speed     = int(self.movespeed + self.acel)

        dirs = sum([self.moveDown, self.moveUp, self.moveLeft, self.moveRight])
        if dirs >= 2:
            speed = int(speed / 1.414)

        if self.moveDown:  self.rect.top  += speed
        if self.moveUp:    self.rect.top  -= speed
        if pygame.sprite.spritecollide(self, obstas, False):
            self.rect.top = prev_top

        if self.moveLeft:  self.rect.left -= speed
        if self.moveRight: self.rect.right += speed
        if pygame.sprite.spritecollide(self, obstas, False):
            self.rect.left = prev_left

        # Walk animation
        moving = self.moveLeft or self.moveRight or self.moveUp or self.moveDown
        if moving and not self.weapon.attacking:
            if   25 <= self.count <= 32: self.rotate = self.weapon.images[0]
            elif 17 <= self.count <= 24: self.rotate = self.weapon.images[1]
            elif  9 <= self.count <= 16: self.rotate = self.weapon.images[2]
            elif  1 <= self.count <=  8: self.rotate = self.weapon.images[3]
            else:                        self.count  = 32
            self.count -= 1

        self.image = pygame.transform.rotate(
            pygame.transform.scale(self.rotate, (int(110*XRATIO), int(110*YRATIO))), -angle)
        self.weapon.rect.center = self.rect.center

        # Find closest visible node (used by enemy pathfinding)
        best = float('inf')
        for node in graph:
            if any(rect_blocks_line(o.rect, node[0], node[1],
                                    self.rect.centerx, self.rect.centery)
                   for o in obstas):
                continue
            d = math.hypot(node[0]-self.rect.centerx, node[1]-self.rect.centery)
            if d < best:
                best = d
                self.closest = node


# ── Enemy ──────────────────────────────────────────────────────────────────────
class Enemy(pygame.sprite.Sprite):
    def __init__(self, weapon_spec, left, top, size, rotation, attack_dist):
        super().__init__()
        if weapon_spec[1] == "BAT":
            self.weapon = Bat(*weapon_spec)
        else:
            self.weapon = Weapon(*weapon_spec)

        self.deadimage = load_img(p("dead.png"))
        self.images    = [pygame.transform.scale(x, (int(size*XRATIO), int(size*YRATIO)))
                          for x in self.weapon.images]
        self.image     = self.images[0]
        self.rotate    = self.image
        self.imagepos  = 0
        self.rect      = pygame.Rect(int(left*XRATIO), int(top*YRATIO),
                                     int(size*XRATIO), int(size*YRATIO))
        self.rotation  = rotation
        self.distance  = attack_dist

        self.see        = False
        self.chase      = False
        self.dead       = False
        self.look       = 0
        self.lookinc    = 1
        self.attack     = False
        self.lastloc    = ()
        self.wait       = 15
        self.wait2      = 60
        self.path       = None
        self.pos        = 1
        self.loc        = pygame.Rect(0, 0, 50, 50)
        self.newpath    = True
        self.seecounter = 0

    def _anim_step(self):
        self.imagepos = (self.imagepos + 1) % 32
        self.rotate   = self.images[self.imagepos // 8]

    def update(self, player, obstas, graph, window_surface, level):
        if self.dead:
            self.image = pygame.transform.scale(self.deadimage,
                                                (int(110*XRATIO), int(110*YRATIO)))
            return

        # Update weapon
        if isinstance(self.weapon, Weapon):
            self.weapon.update(self.rect.centerx, self.rect.centery,
                               player.rect.centerx, player.rect.centery)
        else:
            self.weapon.update(self, player, level)
            self.distance = player.rect.width   # melee range

        # Line-of-sight check
        self.seecounter += 1
        for obs in obstas:
            if rect_blocks_line(obs.rect, player.rect.centerx, player.rect.centery,
                                self.rect.centerx, self.rect.centery):
                self.seecounter = 0
                break

        dist_to_player = math.hypot(player.rect.centerx - self.rect.centerx,
                                    player.rect.centery  - self.rect.centery)
        angle_to_player = angle_wrap(
            math.degrees(math.atan2(self.rect.centerx - player.rect.centerx,
                                    self.rect.centery  - player.rect.centery))
        ) + random.randint(-2, 1)

        in_fov = (self.rotation + 100 >= angle_to_player >= self.rotation - 100 or
                  self.rotation + 100 >= angle_flip(angle_to_player) >= self.rotation - 100)

        if self.seecounter > 5 and in_fov:
            self.rotation = angle_to_player
            if self.wait == 0:
                if dist_to_player < self.distance:
                    self.weapon.attacking = True
                else:
                    self.weapon.attacking = False
                    self.rect.centery -= math.cos(math.radians(angle_to_player)) * self.weapon.walkspeed
                    self.rect.centerx -= math.sin(math.radians(angle_to_player)) * self.weapon.walkspeed
                    self._anim_step()
            else:
                self.wait -= 1
            self.chase = True

        elif self.chase:
            self.weapon.attacking = False
            self.wait = 20

            if self.newpath or self.wait2 == 0:
                # Find closest node to self
                best = float('inf')
                closest = next(iter(graph), None)
                for node in graph:
                    blocked = any(rect_blocks_line(o.rect, node[0], node[1],
                                                   self.rect.centerx, self.rect.centery)
                                  for o in obstas)
                    if not blocked:
                        d = math.hypot(node[0]-self.rect.centerx, node[1]-self.rect.centery)
                        if d < best:
                            best    = d
                            closest = node

                raw = find_path(graph, closest, player.closest)
                self.path    = raw if raw and len(raw) > 1 else None
                self.pos     = 1
                self.loc     = pygame.Rect(0, 0, 50, 50)
                if self.path:
                    self.loc.center = self.path[self.pos]
                self.newpath = False
                self.wait2   = 60

            if self.path:
                if self.loc.colliderect(self.rect):
                    if self.pos < len(self.path) - 1:
                        self.pos += 1
                        self.loc = pygame.Rect(0, 0, 50, 50)
                        self.loc.center = self.path[self.pos]
                    else:
                        self.newpath = True

                chase_angle = angle_wrap(
                    math.degrees(math.atan2(self.rect.centerx - self.loc.centerx,
                                            self.rect.centery  - self.loc.centery)))
                self.rotation  = chase_angle
                self.rect.centery -= math.cos(math.radians(self.rotation)) * self.weapon.walkspeed
                self.rect.centerx -= math.sin(math.radians(self.rotation)) * self.weapon.walkspeed
                if not self.weapon.attacking:
                    self._anim_step()

            self.wait2 -= 1

        # Sound detection (loud guns alert enemies)
        if (player.weapon.attacking and dist_to_player < 700 and
                isinstance(player.weapon, Weapon) and
                player.weapon.name not in ("PISTOL",)):
            self.chase = True

        self.image = pygame.transform.rotate(
            pygame.transform.scale(self.rotate, (int(110*XRATIO), int(110*YRATIO))),
            self.rotation)
        self.weapon.rect.center = self.rect.center


# ── Bat ────────────────────────────────────────────────────────────────────────
class Bat(pygame.sprite.Sprite):
    def __init__(self, walkspeed, name, sfx, enemytype, groundtype, groundloc):
        super().__init__()
        self.images   = ENEMYBATWALK if enemytype else PLAYERBATWALK
        self.images2  = ENEMYBATSWING if enemytype else PLAYERBATSWING
        self.image    = BATGROUND
        self.rect     = self.image.get_rect()

        self.walkspeed = walkspeed
        self.name      = name
        self.sfx       = pygame.mixer.Sound(sfx) if isinstance(sfx, str) else sfx
        self.sfx.set_volume(0.5)

        self.enemytype  = enemytype
        self.groundtype = groundtype
        self.groundloc  = groundloc
        self.groundrect = pygame.Rect(0, 0, 50, 50)

        self.attacking = False
        self.swing     = True
        self.count     = 0
        self.wait      = 0

    def update(self, user, against, level):
        if self.groundtype:
            return
        if self.wait > 0:
            self.wait -= 1
        elif self.attacking and not self.swing:
            self.swing = True
            self.count = 16
            self.sfx.play()
        if self.swing:
            self._swing(user, against, level)

    def _swing(self, user, against, level):
        if   13 <= self.count <= 16: user.rotate = self.images2[0]
        elif  9 <= self.count <= 12: user.rotate = self.images2[1]
        elif  5 <= self.count <=  8: user.rotate = self.images2[2]
        elif  1 <= self.count <=  4: user.rotate = self.images2[3]
        else:
            self.swing = False
        self.count -= 1

        if isinstance(user, Player):
            for enemy in against:
                if pygame.sprite.collide_rect(enemy, user) and not enemy.dead:
                    enemy.dead = True
                    enemy.weapon.groundtype = True
                    level.score += 100 * level.combo
                    level.combo += 1
                    level.comboframes = 90
        else:
            if pygame.sprite.collide_rect(against, user):
                against.dead = True


# ── Weapon ─────────────────────────────────────────────────────────────────────
class Weapon(pygame.sprite.Sprite):
    def __init__(self, playerimages, enemyimages, shootdelay, bullets, walkspeed,
                 accuracy, bulletspeed, bulletsize, ammo, name, sfx,
                 enemytype, groundtype, groundloc, groundimage):
        super().__init__()
        self.playerimages = playerimages
        self.enemyimages  = enemyimages
        self.images       = enemyimages if enemytype else playerimages
        self.image        = groundimage
        self.rect         = self.image.get_rect()

        self.shootdelay   = shootdelay
        self.wait         = 0
        self.bullets      = bullets
        self.walkspeed    = walkspeed
        self.accuracy     = accuracy
        self.bulletspeed  = bulletspeed
        self.bulletsize   = bulletsize
        self.bulletgroup  = pygame.sprite.Group()
        self.ammo         = ammo
        self.attacking    = False
        self.name         = name

        self.sfx = pygame.mixer.Sound(sfx) if isinstance(sfx, str) else sfx
        self.sfx.set_volume(0.5)

        self.enemytype  = enemytype
        self.groundtype = groundtype
        self.groundloc  = groundloc
        self.groundrect = pygame.Rect(0, 0, 50, 50)

    def update(self, curx, cury, x, y):
        if self.groundtype:
            return
        if self.wait > 0:
            self.wait -= 1
        elif self.attacking:
            self._shoot(curx, cury, x, y)

    def _shoot(self, curx, cury, tx, ty):
        if self.ammo <= 0 and not self.enemytype:
            return
        for _ in range(self.bullets):
            acc   = self.accuracy
            angle = angle_wrap(math.degrees(
                math.atan2(tx + random.randint(-acc, acc) - curx,
                            ty + random.randint(-acc, acc) - cury)))
            self.bulletgroup.add(
                Bullet(curx, cury, self.bulletsize, angle, self.bulletsize, self.bulletspeed))
        if not self.enemytype:
            self.ammo -= 1
        self.wait = self.shootdelay
        self.sfx.play()


# ── Bullet ─────────────────────────────────────────────────────────────────────
class Bullet(pygame.sprite.Sprite):
    def __init__(self, startx, starty, size, angle, bulletsize, speed):
        super().__init__()
        self.rect = pygame.Rect(0, 0, size, size)
        self.rect.center = (startx, starty)
        self.image = pygame.Surface([int(size*XRATIO), int(size*YRATIO)])
        self.image.fill(WHITE)
        self.movey = -math.cos(math.radians(angle))
        self.movex =  math.sin(math.radians(angle))
        self.speed = speed
        self.size  = size
        self.delete = False

    def update(self, obstas, targets, level):
        for i in range(1, self.speed + 1):
            check = pygame.Rect(0, 0, self.size, self.size)
            check.centerx = self.rect.centerx + self.movex * i
            check.centery = self.rect.centery - self.movey * i
            for obs in obstas:
                if check.colliderect(obs.rect):
                    self.delete = True
                    return
            for target in targets:
                if not target.dead and check.colliderect(target.rect):
                    self.delete = True
                    target.dead = True
                    if not isinstance(target, Player):
                        level.score += 100 * level.combo
                        level.combo += 1
                        level.comboframes = 90
                        target.weapon.groundtype = True
                    return
        self.rect.centerx += self.movex * self.speed
        self.rect.centery -= self.movey * self.speed


# ── Obstacle ───────────────────────────────────────────────────────────────────
class Obs(pygame.sprite.Sprite):
    def __init__(self, image_path, centerx, centery, width, height):
        super().__init__()
        w, h = int(width * XRATIO), int(height * YRATIO)
        if image_path:
            self.image = pygame.transform.scale(load_img(image_path), (w, h))
        else:
            self.image = pygame.Surface([w, h])
            self.image.fill(BLACK)
        self.rect         = self.image.get_rect()
        self.rect.centerx = int(centerx * XRATIO)
        self.rect.centery = int(centery  * YRATIO)


# ── Screen (one room/section) ──────────────────────────────────────────────────
class Screen(pygame.sprite.Sprite):
    def __init__(self, background, obs_list, enemy_specs, endrect, playerpos):
        super().__init__()
        self.image  = pygame.transform.scale(load_img(background), (WINDOWWIDTH, WINDOWHEIGHT))
        self.rect   = self.image.get_rect()
        self.endrect   = endrect
        self.playerpos = playerpos

        # Build obstacle sprite group (with screen-edge borders)
        self.obstas = pygame.sprite.Group(obs_list)
        self.obstas.add(
            Obs("", -10,      NATY/2,  20, NATY*2),
            Obs("", NATX+10,  NATY/2,  20, NATY*2),
            Obs("", NATX/2,   -10,    NATX,    20),
            Obs("", NATX/2,   NATY+10, NATX,   20),
        )

        # Build nav-mesh graph (nodes spaced every NODEDISTANCE pixels)
        visible_nodes = []
        for x in range(20, WINDOWWIDTH, NODEDISTANCE):
            for y in range(20, WINDOWHEIGHT, NODEDISTANCE):
                if not any(o.rect.collidepoint(x, y) for o in obs_list):
                    visible_nodes.append((x, y))
        self.graph = make_graph(visible_nodes, obs_list)

        # Enemies
        self.enemies = pygame.sprite.Group()
        for spec in enemy_specs:
            self.enemies.add(Enemy(spec[0], spec[1], spec[2], spec[3], spec[4], spec[5]))


# ── Level ──────────────────────────────────────────────────────────────────────
class Level:
    def __init__(self, screens, music, dialogue, player):
        self.screens   = screens
        self.music     = music
        self.curnum    = 0
        self.current   = Screen(*screens[0])
        self.dialogue  = dialogue
        self.player    = player
        self.player.rect.center = self.current.playerpos

        self.playergroup    = pygame.sprite.GroupSingle(player)
        self.backgroundgroup = pygame.sprite.GroupSingle(self.current)

        # Load music but don't play until dialogue ends
        pygame.mixer.music.load(p(music))

        # Scoring / combo
        self.score      = 0
        self.prevscore  = 0
        self.combo      = 1
        self.prevcombo  = 1
        self.comboframes     = 90
        self.prevcomboframes = 90

        # Timers / state
        self.starttime   = 0
        self.endtime     = 0
        self.exitimer    = 120
        self.retrycount  = 0
        self.deathcounter = 0
        self.exit        = False
        self.fadeout     = False
        self.retry       = False
        self.hold        = False
        self.deadscreen  = None

        # Save the player's starting weapon for respawn
        self._save_weapon()

    # ── Weapon save/restore helpers ──────────────────────────────────────────
    def _save_weapon(self):
        pw = self.player.weapon
        if isinstance(pw, Weapon):
            self._saved_weapon = _snapshot(pw)
            self._saved_weapon['_is_gun'] = True
        else:
            self._saved_weapon = {'_is_gun': False}

    def _restore_weapon(self):
        if self._saved_weapon.get('_is_gun'):
            s  = self._saved_weapon
            pw = self.player.weapon
            # Reuse existing Weapon object to avoid Sound re-loading
            if not isinstance(pw, Weapon):
                # Player died while holding bat; rebuild a Weapon from scratch
                dummy = Weapon(s['playerimages'], s['enemyimages'], s['shootdelay'],
                               s['bullets'], s['walkspeed'], s['accuracy'],
                               s['bulletspeed'], s['bulletsize'], max(1, s['ammo']),
                               s['name'], s['sfx'], False, False, (0,0), s['image'])
                self.player.weapon = dummy
            else:
                _restore_snapshot(pw, s, player_side=True)
                pw.ammo = max(1, pw.ammo)
                pw.bulletgroup = pygame.sprite.Group()
        else:
            self.player.weapon = Bat(10, "BAT", p("Weapons/Bat/swing.wav"), False, False, (0,0))

    # ── Weapon pickup / swap ─────────────────────────────────────────────────
    def _try_pickup(self):
        player = self.player
        for enemy in self.current.enemies:
            ew = enemy.weapon
            if not (ew.groundtype and pygame.sprite.collide_rect(player, ew)):
                continue
            pw = player.weapon

            if isinstance(ew, Weapon) and isinstance(pw, Weapon):
                ps = _snapshot(pw)
                es = _snapshot(ew)
                _restore_snapshot(pw, es, player_side=True)
                _restore_snapshot(ew, ps, player_side=False)

            elif isinstance(ew, Weapon) and isinstance(pw, Bat):
                es        = _snapshot(ew)
                bat_center = pw.rect.center
                new_gun   = Weapon(es['playerimages'], es['enemyimages'], es['shootdelay'],
                                   es['bullets'], es['walkspeed'], es['accuracy'],
                                   es['bulletspeed'], es['bulletsize'], es['ammo'],
                                   es['name'], es['sfx'], False, False, (0,0), es['image'])
                new_gun.bulletgroup = es['bulletgroup']
                new_gun.rect.center = player.rect.center
                player.weapon       = new_gun
                enemy.weapon        = Bat(10, "BAT", p("Weapons/Bat/swing.wav"), True, True, (0,0))
                enemy.weapon.rect.center = bat_center

            elif isinstance(ew, Bat) and isinstance(pw, Weapon):
                ps        = _snapshot(pw)
                bat_center = ew.rect.center
                dropped   = Weapon(ps['playerimages'], ps['enemyimages'], ps['shootdelay'],
                                   ps['bullets'], ps['walkspeed'], ps['accuracy'],
                                   ps['bulletspeed'], ps['bulletsize'], ps['ammo'],
                                   ps['name'], ps['sfx'], True, True, (0,0), ps['image'])
                dropped.bulletgroup  = ps['bulletgroup']
                dropped.rect.center  = bat_center
                enemy.weapon         = dropped
                player.weapon        = Bat(10, "BAT", p("Weapons/Bat/swing.wav"), False, False, (0,0))
                player.weapon.rect.center = bat_center
            break   # only pick up one weapon per click

    # ── Core logic ───────────────────────────────────────────────────────────
    def run_logic(self, window_surface):
        if self.dialogue.cont or self.fadeout or self.retry:
            return

        # Combo decay
        self.comboframes -= 1
        if self.comboframes < 0:
            self.combo       = 1
            self.comboframes = 90

        # Player angle (facing mouse)
        mx, my = pygame.mouse.get_pos()
        angle  = math.degrees(math.atan2(my - self.player.rect.centery,
                                          mx - self.player.rect.centerx)) + 90
        # Acceleration
        if self.player.moveLeft or self.player.moveRight or self.player.moveUp or self.player.moveDown:
            if self.player.acel < self.player.movespeed * 0.5:
                self.player.acel += 0.2
        else:
            self.player.acel = 0

        self.player.update(angle, self.current.obstas, self.current.graph)
        self.current.enemies.update(self.player, self.current.obstas,
                                    self.current.graph, window_surface, self)

        # Update bullets
        for enemy in self.current.enemies:
            if isinstance(enemy.weapon, Weapon):
                enemy.weapon.bulletgroup.update(self.current.obstas, [self.player], self)
                for b in list(enemy.weapon.bulletgroup):
                    if b.delete:
                        enemy.weapon.bulletgroup.remove(b)

        if isinstance(self.player.weapon, Weapon):
            self.player.weapon.bulletgroup.update(self.current.obstas, self.current.enemies, self)
            for b in list(self.player.weapon.bulletgroup):
                if b.delete:
                    self.player.weapon.bulletgroup.remove(b)

        # Update player weapon
        if isinstance(self.player.weapon, Weapon):
            self.player.weapon.update(self.player.rect.centerx, self.player.rect.centery, mx, my)
        else:
            self.player.weapon.update(self.player, self.current.enemies, self)

        # Player death
        if self.player.dead:
            self.retry       = True
            self.retrycount  = 0
            self.current     = Screen(*self.screens[self.curnum])
            self.player.dead = False
            self.player.rect.center = self.current.playerpos
            self.deadscreen  = window_surface.copy()
            self.score       = self.prevscore
            self.combo       = self.prevcombo
            self.comboframes = self.prevcomboframes
            self._restore_weapon()
            self.player.moveUp = self.player.moveDown = \
                self.player.moveLeft = self.player.moveRight = False
            return

        # Check all enemies dead
        self.exit = all(e.dead for e in self.current.enemies)

        # Section exit
        if self.exit and self.player.rect.colliderect(self.current.endrect):
            self.exitimer = 120
            self.curnum  += 1
            self.backgroundgroup.remove(self.current)
            if self.curnum <= len(self.screens) - 1:
                self.current = Screen(*self.screens[self.curnum])
                self.player.rect.center = self.current.playerpos
                self.backgroundgroup.add(self.current)
                self.prevscore      = self.score
                self.prevcombo      = self.combo
                self.prevcomboframes = self.comboframes
                self._save_weapon()
            else:
                self.fadeout    = True
                self.endtime    = time.time()
                self.deadscreen = window_surface.copy()
                pygame.mixer.music.load(p("Music/voxeldrum.wav"))
                pygame.mixer.music.play(-1, 0.0)

    # ── Event processing ──────────────────────────────────────────────────────
    def process(self, window_surface, game):
        if self.dialogue.cont:
            return

        if self.fadeout:
            for event in pygame.event.get():
                if event.type == QUIT:
                    terminate()
                elif event.type == KEYDOWN and event.key == K_ESCAPE:
                    game.ingame = False
                    pygame.mixer.music.load(p("Music/bullet.wav"))
                    pygame.mixer.music.play(-1, 0.0)
            return

        if self.retry:
            for event in pygame.event.get():
                if event.type == QUIT:
                    terminate()
                elif event.type == KEYDOWN and event.key == ord('r'):
                    self.retrycount = 0
                    self.retry      = False
            return

        for event in pygame.event.get():
            if event.type == QUIT:
                terminate()
            elif event.type == KEYDOWN:
                k = event.key
                if   k == ord('a'): self.player.moveLeft  = True
                elif k == ord('d'): self.player.moveRight = True
                elif k == ord('w'): self.player.moveUp    = True
                elif k == ord('s'): self.player.moveDown  = True
                elif k == K_ESCAPE: game.pause = True
            elif event.type == KEYUP:
                k = event.key
                if   k == ord('a'): self.player.moveLeft  = False
                elif k == ord('d'): self.player.moveRight = False
                elif k == ord('w'): self.player.moveUp    = False
                elif k == ord('s'): self.player.moveDown  = False
            elif event.type == MOUSEBUTTONDOWN:
                if event.button == 1:
                    self.player.weapon.attacking = True
                elif event.button == 3 and not self.hold:
                    self.hold = True
                    self._try_pickup()
            elif event.type == MOUSEBUTTONUP:
                if event.button == 1:
                    self.player.weapon.attacking = False
                elif event.button == 3:
                    self.hold = False

    # ── Display ───────────────────────────────────────────────────────────────
    def display(self, surf):
        if self.dialogue.cont:
            self.dialogue.display(surf, self)
            return

        if self.fadeout:
            if self.retrycount % 10 == 0:
                self.deadscreen.fill((random.randint(200,255), random.randint(200,255),
                                      random.randint(200,255), 25), None, pygame.BLEND_RGBA_MULT)
            surf.blit(self.deadscreen, (0, 0))
            if self.retrycount > 120:
                blit_text(surf, "LEVEL COMPLETE", 70, YELLOW, (WINDOWWIDTH//2, 200))
            if self.retrycount > 240:
                blit_text(surf, f"SCORE: {self.score}", 70, YELLOW, (WINDOWWIDTH//2, 400))
            if self.retrycount > 360:
                elapsed = round(self.endtime - self.starttime, 2)
                blit_text(surf, f"Time: {elapsed}s", 70, YELLOW, (WINDOWWIDTH//2, 600))
                blit_text(surf, "ESC — RETURN TO MENU", 40, WHITE, (WINDOWWIDTH//2, 750))
            pygame.display.update()
            self.retrycount += 1
            return

        if self.retry:
            self.deadscreen.fill((255, 0, 0, 12), None, pygame.BLEND_RGBA_MULT)
            surf.blit(self.deadscreen, (0, 0))
            if self.retrycount >= 100:
                blit_text(surf, "PRESS R TO RETRY", 70, WHITE, (WINDOWWIDTH//2, WINDOWHEIGHT//2))
            pygame.display.update()
            self.retrycount += 1
            return

        # Normal gameplay render
        surf.fill(BLACK)
        self.backgroundgroup.draw(surf)
        self.current.obstas.draw(surf)
        self.current.enemies.draw(surf)

        # Enemy bullets and dropped weapons
        for enemy in self.current.enemies:
            if isinstance(enemy.weapon, Weapon):
                enemy.weapon.bulletgroup.draw(surf)
            if enemy.weapon.groundtype:
                jitter = (random.randint(-2,2), random.randint(-2,2))
                r = enemy.weapon.rect.move(jitter)
                pygame.draw.rect(surf, (random.randint(180,255), random.randint(180,255),
                                        random.randint(180,255)), r, 3)
                surf.blit(enemy.weapon.image, r)

        if isinstance(self.player.weapon, Weapon):
            self.player.weapon.bulletgroup.draw(surf)

        self.playergroup.draw(surf)

        # HUD (fonts cached — no per-frame Font() creation)
        jitter = max(1, self.combo)   # avoid randrange(0,0)

        def jx(): return random.randint(-jitter, jitter)
        def jy(): return random.randint(-jitter, jitter)

        weapon_str = (f"{self.player.weapon.name}: {self.player.weapon.ammo}"
                      if isinstance(self.player.weapon, Weapon)
                      else self.player.weapon.name)
        blit_text(surf, weapon_str, 40, WHITE,
                  (WINDOWWIDTH + jx(), WINDOWHEIGHT + jy()), anchor="bottomright", bg=BLACK)
        blit_text(surf, f"Score: {self.score}", 40, WHITE,
                  (jx(), WINDOWHEIGHT + jy()), anchor="bottomleft", bg=BLACK)
        blit_text(surf, f"Time: {round(time.time()-self.starttime, 2)}", 40, WHITE,
                  (jx(), jy()), anchor="topleft", bg=BLACK)
        blit_text(surf, f"Combo: {self.combo}", 40, WHITE,
                  (WINDOWWIDTH + jx(), jy()), anchor="topright", bg=BLACK)

        # Section-clear flash
        if self.exit and self.exitimer > 0:
            colour = RED if random.randint(0,1) else WHITE
            blit_text(surf, f"SCREEN {self.curnum+1} COMPLETE", 70, colour,
                      (WINDOWWIDTH//2, 40), anchor="midtop")
            self.exitimer -= 1

        pygame.display.update()


# ── Dialogue ───────────────────────────────────────────────────────────────────
class Dialogue:
    def __init__(self, wordlist, wait):
        self.words      = wordlist
        self.wait       = wait
        self.word       = 0
        self.countframes = 0
        self.q          = 0
        self.cont       = True
        self.stab       = pygame.mixer.Sound(p("Music/hit.wav"))
        self.stab.play()

    def display(self, surf, level):
        if self.word >= len(self.words):
            self.cont = False
            pygame.mixer.music.play(-1, 0.0)
            level.starttime = time.time()
            return

        surf.fill((random.randint(1,255), random.randint(1,255), random.randint(1,255)))
        self.q += random.randint(1, 10)
        colour = (random.randint(1,255), random.randint(1,255), random.randint(1,255))
        for i in range(-180 + self.q, 180 + self.q, random.randint(1, 10)):
            x = WINDOWWIDTH  * math.cos(math.radians(i)) + WINDOWWIDTH  / 2
            y = WINDOWWIDTH  * math.sin(math.radians(i)) + WINDOWHEIGHT / 2
            pygame.draw.aaline(surf, YELLOW, (WINDOWWIDTH//2, WINDOWHEIGHT//2), (x, y))

        size = 110 + random.randint(-100, 100)
        size = max(10, size)
        blit_text(surf, self.words[self.word], size, BLACK, (WINDOWWIDTH//2, WINDOWHEIGHT//2))
        pygame.display.update()

        self.countframes += 1
        if self.countframes == self.wait:
            self.countframes = 0
            self.word += 1
            if self.word < len(self.words):
                self.stab.play()


# ── Game ───────────────────────────────────────────────────────────────────────
class Game:
    def __init__(self):
        self.level   = None
        self.pause   = False
        self.ingame  = False
        self.levels  = False
        self.help    = False
        self.credits = False
        self.count   = 0
        self.rectwidth = 10
        pygame.mixer.music.load(p("Music/bullet.wav"))
        pygame.mixer.music.play(-1, 0.0)

    # ── Menu helpers ─────────────────────────────────────────────────────────
    def _draw_striped_bg(self, surf, col_top, col_bot):
        surf.fill(BLACK)
        self.count += 1
        if self.count > self.rectwidth * 2:
            self.count = 0
        rw = self.rectwidth
        for x in range(-10, WINDOWWIDTH, rw * 2):
            pygame.draw.rect(surf, col_top, (x + self.count, 0,           rw, WINDOWHEIGHT//2 + self.count))
            pygame.draw.rect(surf, col_bot, (x - self.count, WINDOWHEIGHT//2 + self.count, rw, WINDOWHEIGHT))
        pygame.draw.rect(surf, WHITE, (150, 150, WINDOWWIDTH-300, WINDOWHEIGHT-300))

    def _draw_text_list(self, surf, lines, start_y, base_size=65, shrink=0):
        y = start_y
        for i, line in enumerate(lines):
            size = max(12, base_size - i * shrink + random.randint(-1,1))
            r = blit_text(surf, line, size, BLACK, (WINDOWWIDTH//2 + random.randint(-1,1),
                                                     y + random.randint(-1,1)), anchor="midtop")
            y = r.bottom

    # ── Events ───────────────────────────────────────────────────────────────
    def process_events(self, surf):
        if self.ingame and not self.pause:
            self.level.process(surf, self)
            return

        if self.ingame and self.pause:
            for event in pygame.event.get():
                if event.type == QUIT:
                    terminate()
                elif event.type == KEYDOWN:
                    if event.key == K_ESCAPE:
                        self.pause = False
                    elif event.key == K_m:
                        self.pause  = False
                        self.ingame = False
                        pygame.mixer.music.load(p("Music/bullet.wav"))
                        pygame.mixer.music.play(-1, 0.0)
            return

        if self.levels:
            for event in pygame.event.get():
                if event.type == QUIT:
                    terminate()
                elif event.type == KEYDOWN:
                    if event.key == K_ESCAPE:
                        self.levels = False
                    elif event.key == K_1:
                        self._start_level(1)
                    elif event.key == K_2:
                        self._start_level(2)
            return

        if self.help or self.credits:
            for event in pygame.event.get():
                if event.type == QUIT:
                    terminate()
                elif event.type == KEYDOWN and event.key == K_ESCAPE:
                    self.help    = False
                    self.credits = False
            return

        # Main menu
        for event in pygame.event.get():
            if event.type == QUIT:
                terminate()
            elif event.type == KEYDOWN:
                if   event.key == K_ESCAPE: terminate()
                elif event.key == K_1:      self.levels  = True
                elif event.key == K_2:      self.help    = True
                elif event.key == K_3:      self.credits = True

    def _start_level(self, num):
        self.levels = False
        self.ingame = True
        pygame.mixer.music.stop()
        if num == 1:
            self.level = build_level1()
        elif num == 2:
            self.level = build_level2()

    # ── Logic ─────────────────────────────────────────────────────────────────
    def run_logic(self, surf):
        if self.ingame and not self.pause:
            self.level.run_logic(surf)

    # ── Display ───────────────────────────────────────────────────────────────
    def display_frame(self, surf):
        if self.ingame and not self.pause:
            self.level.display(surf)
            return

        if self.ingame and self.pause:
            blit_text(surf, "PAUSED", 110, RED, (WINDOWWIDTH//2, WINDOWHEIGHT//2), bg=WHITE)
            blit_text(surf, "ESC — RESUME     M — MENU", 40, BLACK,
                      (WINDOWWIDTH//2, WINDOWHEIGHT//2 + 120))
            pygame.display.update()
            return

        if self.levels:
            self._draw_striped_bg(surf, GREEN, WHITE)
            self._draw_text_list(surf, [
                "A C T S", " ",
                "1.  L o n e   R o a d",
                "2.  T h e   C o m p o u n d",
                " ", "ESC — BACK",
            ], 170)
            pygame.display.update()
            return

        if self.help:
            self._draw_striped_bg(surf, BLUE, WHITE)
            self._draw_text_list(surf, [
                "I N S T R U C T I O N S", " ",
                "WASD — MOVE", " ",
                "MOUSE — AIM", " ",
                "LEFT CLICK — ATTACK / HOLD TO FIRE", " ",
                "RIGHT CLICK — PICK UP WEAPON", " ",
                "KILL ALL ENEMIES TO UNLOCK EXIT", " ",
                "ESC — PAUSE / BACK",
            ], 170, base_size=44, shrink=1)
            pygame.display.update()
            return

        if self.credits:
            self._draw_striped_bg(surf, YELLOW, WHITE)
            self._draw_text_list(surf, [
                "C R E D I T S", " ",
                "PROGRAMMING — CALLUM GILLIES", " ",
                "ARTWORK — REGAN GILLIES", " ",
                "MUSIC — CALLUM GILLIES", " ",
                "INSPIRED BY HOTLINE MIAMI 1 + 2", " ",
                "THANKS FOR PLAYING :)",
            ], 170, base_size=44, shrink=1)
            pygame.display.update()
            return

        # Main menu
        self._draw_striped_bg(surf, WHITE, RED)
        self._draw_text_list(surf, [
            "C U L T R A", " ",
            "1.  P L A Y", " ",
            "2.  H E L P", " ",
            "3.  C R E D I T S",
        ], 170)
        pygame.display.update()


# ── Level factory helpers ──────────────────────────────────────────────────────
def _obs(key, cx, cy, w, h):
    return Obs(OBSTACLES[key], cx, cy, w, h)

def _wall(cx, cy, w, h):
    return Obs("", cx, cy, w, h)

def _exit_right():
    return pygame.Rect(int((NATX-20)*XRATIO), 0, int(20*XRATIO), int(NATY*YRATIO))

def _exit_bottom(x=960, width=300):
    return pygame.Rect(int((x-width//2)*XRATIO), int(1060*YRATIO),
                       int(width*XRATIO), int(20*YRATIO))

def _exit_top(x=960, width=300):
    return pygame.Rect(int((x-width//2)*XRATIO), 0,
                       int(width*XRATIO), int(20*YRATIO))

def _spawn_left():
    return (int(100*XRATIO), int(NATY//2*YRATIO))

def _spawn_top_centre():
    return (int(960*XRATIO), int(50*YRATIO))

def _spawn_bottom_centre():
    return (int(960*XRATIO), int((NATY-50)*YRATIO))


# ── Level 1 — Lone Road ────────────────────────────────────────────────────────
def build_level1():
    LR = "Acts/Lone Road"
    screens = [
        (f"{LR}/section1.png",
         [_wall(1200, NATY/2, 50, 600)],
         [(ENEMYPISTOLCLASS,1250,360,110,270,500),(ENEMYPISTOLCLASS,1250,720,110,270,500)],
         _exit_right(), _spawn_left()),

        (f"{LR}/section2.png",
         [_obs("redcar",800,600,610,266)],
         [(ENEMYBATCLASS,1600,600,110,90,500),(ENEMYSHOTGUNCLASS,1400,200,110,90,1000)],
         _exit_right(), _spawn_left()),

        (f"{LR}/section3.png",
         [],
         [(ENEMYBATCLASS,800,216,110,90,500),(ENEMYBATCLASS,1000,432,110,90,500),
          (ENEMYBATCLASS,1200,648,110,90,500),(ENEMYBATCLASS,1400,864,110,90,500)],
         _exit_right(), _spawn_left()),

        (f"{LR}/section4.png",
         [_obs("brownchair",802,216,138,126), _obs("table1",700,547,294,294),
          _obs("plant",545,955,174,174),      _obs("couch",1115,535,168,336),
          _obs("table2",1547,750,252,384),    _obs("kitchen1",1590,68,402,126),
          _obs("kitchen2",1849,203,132,396),
          _wall(391,855,22,450), _wall(391,224,22,450),
          _wall(1206,347,10,720), _wall(1206,984,10,192)],
         [(ENEMYBATCLASS,200,200,110,180,500),(ENEMYBATCLASS,200,880,110,0,500),
          (ENEMYSMGCLASS,1050,120,120,135,1000),(ENEMYSHOTGUNCLASS,1800,850,110,0,500),
          (ENEMYSHOTGUNCLASS,1325,550,110,180,500),(ENEMYPISTOLCLASS,950,950,110,45,700)],
         pygame.Rect(int(1770*XRATIO),int(952*YRATIO),int(129*XRATIO),int(151*YRATIO)),
         _spawn_left()),

        (f"{LR}/section5.png",
         [_wall(1458,118,20,236), _wall(734,10,1430,20), _wall(10,544,20,1087),
          _wall(420,1070,1070,20), _wall(1130,800,20,520), _wall(1520,1070,800,20),
          _wall(1910,650,20,825), _wall(1760,225,320,20),
          _wall(375,295,250,250), _wall(375,784,250,250),
          _wall(1515,784,250,250), _wall(800,550,45,750)],
         [(ENEMYPISTOLCLASS,925,420,110,-90,500),(ENEMYBATCLASS,925,600,110,0,500),
          (ENEMYBATCLASS,925,780,110,0,500),(ENEMYSMGCLASS,1200,725,110,-10,500),
          (ENEMYBATCLASS,1450,950,110,0,500),(ENEMYSHOTGUNCLASS,1715,750,110,10,500),
          (ENEMYBATCLASS,580,250,110,0,500),(ENEMYBATCLASS,580,750,110,180,500),
          (ENEMYPISTOLCLASS,310,50,110,-90,500),(ENEMYSHOTGUNCLASS,310,500,110,-90,500),
          (ENEMYSMGCLASS,310,950,110,-90,500),(ENEMYSMGCLASS,30,230,110,-90,500),
          (ENEMYSMGCLASS,30,740,110,-90,500)],
         _exit_bottom(960,300), (int(1800*XRATIO), int(50))),

        (f"{LR}/section6.png",
         [_wall(400,540,820,1080), _wall(1520,540,820,1080)],
         [(ENEMYBATCLASS,910,400,110,0,500),(ENEMYBATCLASS,910,550,110,0,500),
          (ENEMYBATCLASS,910,700,110,0,500),(ENEMYBATCLASS,960,850,110,0,500),
          (ENEMYBATCLASS,960,1000,110,0,500)],
         _exit_bottom(960,300), _spawn_top_centre()),

        (f"{LR}/section7.png",
         [_wall(125,540,250,1080), _wall(1795,540,250,1080),
          _wall(870,840,1245,480), _wall(550,225,250,450), _wall(1300,120,1300,275)],
         [(ENEMYBATCLASS,280,460,110,0,500),(ENEMYBATCLASS,1530,930,110,0,500),
          (ENEMYSHOTGUNCLASS,1530,430,110,90,800),(ENEMYSMGCLASS,1100,310,130,180,500),
          (ENEMYPISTOLCLASS,750,310,130,220,500)],
         pygame.Rect(int(1490*XRATIO),int(1010*YRATIO),int(170*XRATIO),int(50*YRATIO)),
         (int(350*XRATIO), int(50*YRATIO))),

        (f"{LR}/section8.png",
         [_wall(410,10,820,20), _wall(10,540,20,1080), _wall(960,1070,1920,20),
          _wall(1910,540,20,1080), _wall(1510,10,820,20),
          _obs("barrier",960,315,1120,80), _wall(960,730,50,480)],
         [(ENEMYBATCLASS,1820,100,110,90,500),(ENEMYBATCLASS,100,100,110,-90,500),
          (ENEMYSHOTGUNCLASS,100,900,110,0,500),(ENEMYBATCLASS,250,600,110,0,500),
          (ENEMYSMGCLASS,400,900,110,0,500),(ENEMYBATCLASS,550,600,110,0,500),
          (ENEMYPISTOLCLASS,700,900,110,0,500),(ENEMYSHOTGUNCLASS,1820,900,110,0,500),
          (ENEMYBATCLASS,1670,600,110,0,500),(ENEMYSMGCLASS,1520,900,110,0,500),
          (ENEMYBATCLASS,1370,600,110,0,500),(ENEMYPISTOLCLASS,1220,900,110,0,500)],
         pygame.Rect(0, 0, WINDOWWIDTH, WINDOWHEIGHT),
         _spawn_top_centre()),
    ]
    return Level(screens, "Music/skyline.wav",
                 Dialogue("ENTER THE TOWN.".split(), 60),
                 Player(Bat(10, "BAT", p("Weapons/Bat/swing.wav"), False, False, (0,0))))


# ── Level 2 — The Compound ─────────────────────────────────────────────────────
def build_level2():
    TC = "Acts/The Compound"
    screens = [
        # 1 — Entry Gate: two pistol guards flanking a barrier
        (f"{TC}/section1.png",
         [_wall(960,270,440,30), _wall(960,810,440,30)],
         [(ENEMYPISTOLCLASS,1350,200,110,200,600),(ENEMYPISTOLCLASS,1350,880,110,160,600)],
         _exit_right(), _spawn_left()),

        # 2 — Parking Lot: cars as cover, mixed enemy types
        (f"{TC}/section2.png",
         [_obs("bluecar",560,280,610,266), _obs("redcar",1360,780,610,266)],
         [(ENEMYBATCLASS,900,320,110,180,500),(ENEMYSHOTGUNCLASS,1550,280,110,180,900),
          (ENEMYPISTOLCLASS,480,820,110,0,600),(ENEMYBATCLASS,1200,540,110,270,500)],
         _exit_right(), _spawn_left()),

        # 3 — Loading Dock: crate maze, bat rush + SMG in back
        (f"{TC}/section3.png",
         [_obs("crate",380,240,150,150), _obs("crate",680,240,150,150),
          _obs("crate",380,540,150,150), _obs("crate",680,540,150,150),
          _obs("crate",980,390,150,150), _obs("crate",1280,240,150,150),
          _obs("crate",1580,540,150,150), _obs("crate",1280,780,150,150)],
         [(ENEMYBATCLASS,520,380,110,90,500),(ENEMYBATCLASS,580,700,110,0,500),
          (ENEMYBATCLASS,800,460,110,180,500),(ENEMYBATCLASS,1100,700,110,270,500),
          (ENEMYSMGCLASS,1480,380,110,180,700)],
         _exit_right(), _spawn_left()),

        # 4 — Guard Barracks: furniture cover, six varied guards
        (f"{TC}/section4.png",
         [_obs("table1",380,300,294,294), _obs("table2",920,720,252,384),
          _obs("brownchair",560,170,138,126), _obs("couch",1430,420,168,336),
          _wall(700,540,10,600), _wall(1100,270,10,540)],
         [(ENEMYBATCLASS,200,200,110,90,500),(ENEMYBATCLASS,200,880,110,0,500),
          (ENEMYPISTOLCLASS,720,180,110,180,600),(ENEMYSHOTGUNCLASS,1620,300,110,180,800),
          (ENEMYSMGCLASS,1120,820,110,135,700),(ENEMYPISTOLCLASS,860,580,110,90,600)],
         pygame.Rect(int(1770*XRATIO),int(952*YRATIO),int(129*XRATIO),int(151*YRATIO)),
         _spawn_left()),

        # 5 — Armory Corridor: narrow channels, ambush left and right
        (f"{TC}/section5.png",
         [_wall(960,10,1920,20), _wall(10,540,20,1080), _wall(1910,540,20,1080),
          _wall(960,1070,1920,20),
          _wall(480,270,960,30), _wall(480,810,960,30),
          _wall(200,540,30,600),
          _wall(1440,270,30,270), _wall(1440,810,30,270),
          _obs("crate",700,540,150,150), _obs("crate",1100,540,150,150)],
         [(ENEMYBATCLASS,480,540,110,90,500),(ENEMYSMGCLASS,720,540,110,180,600),
          (ENEMYPISTOLCLASS,960,390,110,180,600),(ENEMYBATCLASS,960,690,110,0,500),
          (ENEMYSHOTGUNCLASS,1200,540,110,180,800),
          (ENEMYSMGCLASS,1570,200,110,90,600),(ENEMYSMGCLASS,1570,880,110,-90,600)],
         _exit_bottom(960,300), (int(1800*XRATIO), int(50))),

        # 6 — Courtyard: open arena, crates as cover, snipers at edges
        (f"{TC}/section6.png",
         [_obs("crate",380,240,150,150), _obs("crate",1540,240,150,150),
          _obs("crate",380,840,150,150), _obs("crate",1540,840,150,150),
          _obs("barrier",960,540,420,60),
          _wall(960,10,1920,20), _wall(960,1070,1920,20)],
         [(ENEMYPISTOLCLASS,580,200,110,90,700),(ENEMYPISTOLCLASS,1420,200,110,90,700),
          (ENEMYBATCLASS,700,540,110,90,500),(ENEMYBATCLASS,1200,540,110,180,500),
          (ENEMYSHOTGUNCLASS,580,900,110,-90,800),(ENEMYSHOTGUNCLASS,1420,900,110,-90,800),
          (ENEMYSMGCLASS,960,250,110,90,700),(ENEMYSMGCLASS,960,860,110,-90,700)],
         _exit_right(), _spawn_top_centre()),

        # 7 — Server Room: kitchen cover, heavy SMG presence, exit at top
        (f"{TC}/section7.png",
         [_obs("kitchen1",480,100,402,126), _obs("kitchen2",109,270,132,396),
          _obs("kitchen1",1440,100,402,126), _obs("kitchen2",1811,270,132,396),
          _obs("table1",960,540,294,294),
          _wall(960,10,1920,20), _wall(960,1070,1920,20),
          _wall(550,540,10,600), _wall(1370,540,10,600)],
         [(ENEMYSMGCLASS,290,200,110,90,600),(ENEMYSMGCLASS,290,600,110,90,600),
          (ENEMYBATCLASS,600,400,110,90,500),
          (ENEMYSMGCLASS,960,250,110,90,600),
          (ENEMYPISTOLCLASS,1420,200,110,180,600),(ENEMYSMGCLASS,1660,600,110,180,600)],
         _exit_top(960,300), _spawn_bottom_centre()),

        # 8 — Control Room: final showdown, all weapon types, full-screen exit
        (f"{TC}/section8.png",
         [_wall(410,10,820,20), _wall(10,540,20,1080),
          _wall(960,1070,1920,20), _wall(1910,540,20,1080), _wall(1510,10,820,20),
          _obs("barrier",480,300,60,480), _obs("barrier",1440,300,60,480),
          _obs("table2",960,540,252,384), _wall(960,730,50,480)],
         [(ENEMYBATCLASS,200,150,110,90,500),(ENEMYBATCLASS,1720,150,110,-90,500),
          (ENEMYPISTOLCLASS,200,500,110,90,600),(ENEMYPISTOLCLASS,1720,500,110,-90,600),
          (ENEMYSHOTGUNCLASS,200,900,110,0,800),(ENEMYSHOTGUNCLASS,1720,900,110,0,800),
          (ENEMYSMGCLASS,680,200,110,90,600),(ENEMYSMGCLASS,1240,200,110,-90,600),
          (ENEMYBATCLASS,680,900,110,0,500),(ENEMYBATCLASS,1240,900,110,0,500),
          (ENEMYSMGCLASS,960,380,110,90,700),(ENEMYPISTOLCLASS,960,860,110,-90,600)],
         pygame.Rect(0, 0, WINDOWWIDTH, WINDOWHEIGHT),
         _spawn_top_centre()),
    ]
    return Level(screens, "Music/descent.wav",
                 Dialogue("BREACH THE COMPOUND.".split(), 60),
                 Player(Weapon(PLAYERPISTOL, ENEMYPISTOL, 20, 1, 12, 5, 80, 7, 12, "PISTOL",
                               p("Weapons/Pistol/pistol.wav"), False, False, (0,0), PISTOLGROUND)))


# ── Level 2 background generator ──────────────────────────────────────────────
def _generate_compound_backgrounds():
    """Create background PNGs for The Compound if they don't already exist."""
    act_dir = p("Acts/The Compound")
    os.makedirs(act_dir, exist_ok=True)

    # (floor_rgb, grid_rgb, accent_rgb, accent_axis)
    configs = [
        ((52, 52, 58), (36, 36, 42), (210, 160, 60),  "h"),  # 1 Entry — warm stone
        ((38, 52, 44), (26, 36, 30), ( 80, 200, 100), "v"),  # 2 Parking — green asphalt
        ((52, 48, 38), (36, 34, 26), (200, 120, 50),  "d"),  # 3 Loading — orange concrete
        ((44, 38, 54), (30, 26, 38), (130, 100, 200), "h"),  # 4 Barracks — purple
        ((34, 34, 46), (22, 22, 30), (220,  50,  50), "v"),  # 5 Armory — red alert
        ((54, 54, 38), (38, 38, 26), (200, 190,  50), "d"),  # 6 Courtyard — yellow
        ((34, 48, 54), (22, 34, 38), ( 50, 200, 220), "h"),  # 7 Server room — cyan
        ((54, 34, 34), (38, 22, 22), (255,  80,  80), "v"),  # 8 Control — crimson boss
    ]

    for i, (floor, grid, accent, axis) in enumerate(configs, start=1):
        dest = os.path.join(act_dir, f"section{i}.png")
        if os.path.exists(dest):
            continue

        surf = pygame.Surface((NATX, NATY))
        surf.fill(floor)

        # Tile grid
        for x in range(0, NATX, 120):
            pygame.draw.line(surf, grid, (x, 0), (x, NATY), 1)
        for y in range(0, NATY, 120):
            pygame.draw.line(surf, grid, (0, y), (NATX, y), 1)

        # Dark border (simulates walls)
        border = tuple(max(0, c - 20) for c in grid)
        pygame.draw.rect(surf, border, (0,        0,        NATX, 60))
        pygame.draw.rect(surf, border, (0,        NATY-60,  NATX, 60))
        pygame.draw.rect(surf, border, (0,        0,        60,   NATY))
        pygame.draw.rect(surf, border, (NATX-60,  0,        60,   NATY))

        # Accent line/pattern
        if axis == "h":
            pygame.draw.rect(surf, accent, (60, NATY//2 - 3, NATX-120, 6))
        elif axis == "v":
            pygame.draw.rect(surf, accent, (NATX//2 - 3, 60, 6, NATY-120))
        else:  # diagonal
            for off in range(0, NATX + NATY, 240):
                pygame.draw.line(surf, accent, (off, 0), (0, off), 2)

        pygame.image.save(surf, dest)


# ── Entry point ────────────────────────────────────────────────────────────────
def main():
    pygame.init()
    pygame.mixer.init()

    window = pygame.display.set_mode((WINDOWWIDTH, WINDOWHEIGHT), 0, 32)
    pygame.display.set_caption("CULTRA")

    # ── Pre-load all sprites / weapon classes into globals ──────────────────
    global ENEMYSHOTGUN, PLAYERSHOTGUN, SHOTGUNGROUND
    global ENEMYPISTOL,  PLAYERPISTOL,  PISTOLGROUND
    global ENEMYSMG,     PLAYERSMG,     SMGGROUND
    global ENEMYBATWALK, PLAYERBATWALK, ENEMYBATSWING, PLAYERBATSWING, BATGROUND
    global ENEMYSHOTGUNCLASS, ENEMYPISTOLCLASS, ENEMYSMGCLASS, ENEMYBATCLASS
    global PLAYERSHOTGUNCLASS, PLAYERPISTOLCLASS, PLAYERSMGCLASS, PLAYERBATCLASS
    global OBSTACLES

    def _walk(folder, prefix, n=4):
        return [load_img(p(f"Weapons/{folder}/playerwalk/player{prefix}walk{i}.png"))
                for i in range(1, n+1)]
    def _ewalk(folder, prefix, n=4):
        return [load_img(p(f"Weapons/{folder}/enemywalk/enemy{prefix}walk{i}.png"))
                for i in range(1, n+1)]
    PLAYERSHOTGUN = _walk("Shotgun", "shotgun")
    ENEMYSHOTGUN  = _ewalk("Shotgun", "shotgun")
    SHOTGUNGROUND = load_img(p("Weapons/Shotgun/shotgunground.png"))

    PLAYERPISTOL  = _walk("Pistol", "pistol")
    ENEMYPISTOL   = _ewalk("Pistol", "pistol")
    PISTOLGROUND  = load_img(p("Weapons/Pistol/pistolground.png"))

    PLAYERSMG     = _walk("Smg", "smg")
    ENEMYSMG      = _ewalk("Smg", "smg")
    SMGGROUND     = load_img(p("Weapons/Smg/smgground.png"))

    PLAYERBATWALK  = _walk("Bat", "bat")
    ENEMYBATWALK   = _ewalk("Bat", "bat")
    PLAYERBATSWING = [load_img(p(f"Weapons/Bat/playerbatswing/playerbatswing{i}.png")) for i in range(1,5)]
    ENEMYBATSWING  = [load_img(p(f"Weapons/Bat/enemybatswing/enemybatswing{i}.png"))   for i in range(1,5)]
    BATGROUND      = load_img(p("Weapons/Bat/batground.png"))

    # Weapon class tuples: (playerimages, enemyimages, shootdelay, bullets,
    #   walkspeed, accuracy, bulletspeed, bulletsize, ammo, name, sfx,
    #   enemytype, groundtype, groundloc, groundimage)
    _sg_sfx = p("Weapons/Shotgun/shotgun.wav")
    _ps_sfx = p("Weapons/Pistol/pistol.wav")
    _sm_sfx = p("Weapons/Smg/smg.wav")
    _bt_sfx = p("Weapons/Bat/swing.wav")

    PLAYERSHOTGUNCLASS = (PLAYERSHOTGUN,ENEMYSHOTGUN,60,6,7,150,60,8,2,"SHOTGUN",_sg_sfx,False,False,(0,0),SHOTGUNGROUND)
    ENEMYSHOTGUNCLASS  = (PLAYERSHOTGUN,ENEMYSHOTGUN,60,6,7,150,60,8,2,"SHOTGUN",_sg_sfx,True, False,(0,0),SHOTGUNGROUND)

    PLAYERPISTOLCLASS  = (PLAYERPISTOL,ENEMYPISTOL,20,1,12,5,80,7,6,"PISTOL",_ps_sfx,False,False,(0,0),PISTOLGROUND)
    ENEMYPISTOLCLASS   = (PLAYERPISTOL,ENEMYPISTOL,20,1,7, 5,80,7,6,"PISTOL",_ps_sfx,True, False,(0,0),PISTOLGROUND)

    PLAYERSMGCLASS     = (PLAYERSMG,ENEMYSMG,3,1,8,40,70,2,12,"SMG",_sm_sfx,False,False,(0,0),SMGGROUND)
    ENEMYSMGCLASS      = (PLAYERSMG,ENEMYSMG,3,1,8,40,70,2,12,"SMG",_sm_sfx,True, False,(0,0),SMGGROUND)

    PLAYERBATCLASS     = (10,"BAT",_bt_sfx,False,False,(0,0))
    ENEMYBATCLASS      = (10,"BAT",_bt_sfx,True, False,(0,0))

    OBSTACLES = {
        "bluecar":    p("Obstacles/bluecar.png"),
        "redcar":     p("Obstacles/redcar.png"),
        "crate":      p("Obstacles/crate.png"),
        "barrier":    p("Obstacles/barrier.png"),
        "brownchair": p("Obstacles/brownchair.png"),
        "bluechair":  p("Obstacles/brownchair.png"),
        "couch":      p("Obstacles/couch.png"),
        "plant":      p("Obstacles/plant.png"),
        "kitchen1":   p("Obstacles/kitchen1.png"),
        "kitchen2":   p("Obstacles/kitchen2.png"),
        "table1":     p("Obstacles/table1.png"),
        "table2":     p("Obstacles/table2.png"),
    }

    # Generate Level 2 backgrounds once
    _generate_compound_backgrounds()

    game  = Game()
    clock = pygame.time.Clock()

    while True:
        game.process_events(window)
        game.run_logic(window)
        game.display_frame(window)
        clock.tick(FRAMERATE)


if __name__ == "__main__":
    main()
