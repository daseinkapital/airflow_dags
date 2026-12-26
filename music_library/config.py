from shared_utility.config import STORAGE_ROOT


MUSIC_STAGE_DIR = str(STORAGE_ROOT / 'staging' / 'music' / 'spytify')
MUSIC_PROD_DIR = str(STORAGE_ROOT / 'music' / 'spytify')
DRY_RUN = False
ARTIST_LIMIT = 0
MAX_COVER_SIZE = 300
MUSICBRAINZ_APP_NAME = 'selfhosting-music-validator'
MUSICBRAINZ_APP_VERSION = '0.3'
MUSICBRAINZ_CONTACT_URL = 'https://github.com/andrew/selfhosting'

USER_AGENT = f'{MUSICBRAINZ_APP_NAME}/{MUSICBRAINZ_APP_VERSION}'
AUDIO_EXTENSIONS = {'.mp3', '.flac', '.m4a', '.mp4', '.ogg', '.opus', '.aac', '.wav', '.wma'}
COVER_NAMES = ('cover.jpg', 'cover.jpeg', 'cover.png', 'cover.webp')
SPYTIFY = 'spytify'
SPYTIFY_COMMENT = 'recorded with spytify'
MUSICBRAINZ_MIN_INTERVAL = 1.0
COVER_ARCHIVE = 'https://coverartarchive.org'
RELEASE_INCLUDES = ['artists', 'recordings', 'artist-credits', 'release-groups']
