CREATE TABLE IF NOT EXISTS media(id INTEGER PRIMARY KEY, content BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS maps(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, stars INTEGER NOT NULL CHECK(stars BETWEEN 1 AND 7), image TEXT NOT NULL, tag TEXT NOT NULL DEFAULT '', release_date TEXT, catalog_order INTEGER);
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, uid TEXT NOT NULL UNIQUE, nick TEXT NOT NULL, password TEXT NOT NULL, session_version INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'pending', role TEXT NOT NULL DEFAULT 'member', admin_role TEXT NOT NULL DEFAULT '', team INTEGER NOT NULL DEFAULT 0, city TEXT, avatar INTEGER REFERENCES media, system_only INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS news(id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL, photo INTEGER REFERENCES media, author INTEGER REFERENCES users, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS assessment_notice(
    id INTEGER PRIMARY KEY CHECK(id=1),
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    photo INTEGER REFERENCES media,
    updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS week_notices(
    team INTEGER PRIMARY KEY CHECK(team IN (1,2,3)),
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    photo INTEGER REFERENCES media,
    updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS weeks(
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    deadline TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'draft',
    map INTEGER REFERENCES maps,
    vote_deadline TEXT,
    team INTEGER NOT NULL DEFAULT 1 CHECK(team IN (1,2,3)),
    passcode_only INTEGER NOT NULL DEFAULT 0 CHECK(passcode_only IN (0,1)),
    unified INTEGER NOT NULL DEFAULT 0 CHECK(unified IN (0,1)),
    merged_into INTEGER REFERENCES weeks(id)
);
CREATE TABLE IF NOT EXISTS draws(id INTEGER PRIMARY KEY, week INTEGER NOT NULL REFERENCES weeks, map INTEGER NOT NULL REFERENCES maps);
CREATE TABLE IF NOT EXISTS options(week INTEGER NOT NULL REFERENCES weeks, map INTEGER NOT NULL REFERENCES maps, votes INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(week,map));
CREATE TABLE IF NOT EXISTS voters(week INTEGER NOT NULL REFERENCES weeks, user INTEGER NOT NULL REFERENCES users, PRIMARY KEY(week,user));
CREATE TABLE IF NOT EXISTS entries(
    week INTEGER NOT NULL REFERENCES weeks,
    user INTEGER NOT NULL REFERENCES users,
    time TEXT NOT NULL,
    ticks INTEGER NOT NULL,
    photo INTEGER REFERENCES media,
    updated TEXT NOT NULL,
    passcode TEXT,
    team INTEGER NOT NULL DEFAULT 1 CHECK(team IN (1,2,3)),
    PRIMARY KEY(week,user),
    CHECK ((photo IS NOT NULL) != (passcode IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS prizes(
    id INTEGER PRIMARY KEY,
    week INTEGER NOT NULL REFERENCES weeks,
    round INTEGER NOT NULL,
    user INTEGER NOT NULL REFERENCES users,
    place INTEGER NOT NULL,
    lo INTEGER NOT NULL,
    hi INTEGER NOT NULL,
    prize_name TEXT NOT NULL DEFAULT '',
    UNIQUE(week,user)
);
CREATE TABLE IF NOT EXISTS matches(id INTEGER PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users, name TEXT NOT NULL, start TEXT NOT NULL, kind TEXT NOT NULL, target INTEGER NOT NULL, sides TEXT NOT NULL, players TEXT NOT NULL, pool TEXT NOT NULL, mode TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'live', ranking TEXT);
CREATE TABLE IF NOT EXISTS sets(id INTEGER PRIMARY KEY, match INTEGER NOT NULL REFERENCES matches, mode TEXT NOT NULL, lineup TEXT, initial_hp TEXT, win_mode INTEGER NOT NULL DEFAULT 0 CHECK(win_mode IN (0,1)), winner INTEGER CHECK(winner IN (0,1)));
CREATE TABLE IF NOT EXISTS games(id INTEGER PRIMARY KEY, stage INTEGER NOT NULL REFERENCES sets, map INTEGER NOT NULL REFERENCES maps, scores TEXT NOT NULL, times TEXT, damage TEXT);
CREATE TABLE IF NOT EXISTS match_recorders(
    match_id INTEGER NOT NULL REFERENCES matches(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    PRIMARY KEY(match_id, user_id)
);
CREATE TABLE IF NOT EXISTS match_drivers(
    match_id INTEGER NOT NULL REFERENCES matches(id),
    nick TEXT NOT NULL,
    user_id INTEGER REFERENCES users(id),
    PRIMARY KEY(match_id,nick)
);
CREATE TABLE IF NOT EXISTS race_times(
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    nick TEXT NOT NULL,
    time TEXT NOT NULL,
    PRIMARY KEY(game_id,nick)
);
CREATE TABLE IF NOT EXISTS personal_times(
    user_id INTEGER NOT NULL REFERENCES users(id),
    map INTEGER NOT NULL REFERENCES maps(id),
    time TEXT NOT NULL,
    PRIMARY KEY(user_id,map)
);
CREATE TABLE IF NOT EXISTS member_notes(
    owner INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    target INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
    note TEXT NOT NULL CHECK(length(note) BETWEEN 1 AND 60),
    PRIMARY KEY(owner,target)
);
CREATE TABLE IF NOT EXISTS saved_round_scores(
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    mode TEXT NOT NULL CHECK(mode IN ('wins','points','hp')),
    data TEXT NOT NULL,
    PRIMARY KEY(game_id,mode)
);

-- Retain the race name only for matches recorded before a member left.
CREATE TABLE IF NOT EXISTS former_drivers(
    match_id INTEGER NOT NULL,
    nick TEXT NOT NULL,
    PRIMARY KEY(match_id,nick),
    FOREIGN KEY(match_id,nick) REFERENCES match_drivers(match_id,nick) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS poster_artwork(
    match_id INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    part TEXT NOT NULL,
    car INTEGER NOT NULL,
    track INTEGER NOT NULL,
    PRIMARY KEY(match_id,part)
);
