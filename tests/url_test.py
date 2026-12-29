from xitosql import Database, DatabaseURL, parse_url
from xitosql.url import percent_decode, resolve_url

def expect_value_error(fn, expected_substring: str = ""):
    try:
        fn()
        assert False, f"expected ValueError containing {expected_substring!r}"
    except ValueError as err:
        if expected_substring:
            assert expected_substring in str(err), f"got {str(err)!r}, expected {expected_substring!r}"

def test_parse_valid_urls():
    parsed = parse_url("mysql://app:secret@db.example.com:3307/shop?pool_size=20&connect_timeout=2.5&query_timeout=15")
    assert parsed.dialect == "mysql"
    assert parsed.driver is None
    assert parsed.user == "app"
    assert parsed.password == "secret"
    assert parsed.host == "db.example.com"
    assert parsed.port == 3307
    assert parsed.database == "shop"
    assert parsed.options["pool_size"] == "20"
    assert parsed.options["connect_timeout"] == "2.5"
    assert parsed.options["query_timeout"] == "15"

    with_driver = parse_url("MYSQL+LibMySQLClient://127.0.0.1/shop")
    assert with_driver.dialect == "mysql"
    assert with_driver.driver == "libmysqlclient"
    assert with_driver.user is None
    assert with_driver.password is None
    assert with_driver.host == "127.0.0.1"
    assert with_driver.port is None
    assert with_driver.database == "shop"

    minimal = parse_url("mysql://127.0.0.1")
    assert minimal.host == "127.0.0.1"
    assert minimal.port is None
    assert minimal.user is None
    assert minimal.password is None
    assert minimal.database is None
    assert len(minimal.options) == 0

    trailing = parse_url("mysql://127.0.0.1/?")
    assert trailing.database is None
    assert len(trailing.options) == 0

    user_only = parse_url("mysql://app@127.0.0.1/shop")
    assert user_only.user == "app"
    assert user_only.password is None

    empty_pass = parse_url("mysql://app:@127.0.0.1/shop")
    assert empty_pass.user == "app"
    assert empty_pass.password == ""

    empty_user = parse_url("mysql://:secret@127.0.0.1/shop")
    assert empty_user.user == ""
    assert empty_user.password == "secret"

    pg = parse_url("postgresql+psycopg://pguser:pgpass@db.internal:5432/analytics")
    assert pg.dialect == "postgresql"
    assert pg.driver == "psycopg"
    assert pg.user == "pguser"
    assert pg.password == "pgpass"
    assert pg.host == "db.internal"
    assert pg.port == 5432
    assert pg.database == "analytics"

def test_percent_decoding():
    parsed = parse_url("mysql://u%3Aser%401:p%40ss%3Aw%2Fo%25r%23d%3F%26%20!@127.0.0.1:3306/my%2Fdb%20name?pool_size=%34")
    assert parsed.user == "u:ser@1"
    assert parsed.password == "p@ss:w/o%r#d?& !"
    assert parsed.database == "my/db name"
    assert parsed.options["pool_size"] == "4"

    utf8 = parse_url("mysql://user:%C3%A9%E0%A4%A8@127.0.0.1/db_%C3%A9")
    assert utf8.password == "éन"
    assert utf8.database == "db_é"

    assert percent_decode("नेपाल%401") == "नेपाल@1"

    plus_vs_space = parse_url("mysql://a+b:c+d%20e@127.0.0.1/my+db%20name?note=x+y%20z")
    assert plus_vs_space.user == "a+b"
    assert plus_vs_space.password == "c+d e"
    assert plus_vs_space.database == "my+db name"
    assert plus_vs_space.options["note"] == "x+y z"

    expect_value_error(lambda: percent_decode("abc%"), "percent-encoding")
    expect_value_error(lambda: percent_decode("abc%2"), "percent-encoding")
    expect_value_error(lambda: percent_decode("abc%ZZ"), "percent-encoding")
    expect_value_error(lambda: percent_decode("abc%2G"), "percent-encoding")
    expect_value_error(lambda: percent_decode("%FF%FE"), "UTF-8")
    expect_value_error(lambda: percent_decode("a%00b"), "NUL byte")
    expect_value_error(lambda: percent_decode("a\x00b"), "NUL byte")

def test_ipv6_hosts():
    no_port = parse_url("mysql://[::1]/shop")
    assert no_port.host == "::1"
    assert no_port.port is None
    assert no_port.database == "shop"

    with_port = parse_url("mysql://app:secret@[2001:db8::1]:3307/shop")
    assert with_port.user == "app"
    assert with_port.password == "secret"
    assert with_port.host == "2001:db8::1"
    assert with_port.port == 3307
    assert with_port.database == "shop"

    db = Database("mysql://[::1]/shop")
    assert db.host == "::1"
    assert db.port == 3306
    assert db.database == "shop"

    expect_value_error(lambda: parse_url("mysql://[::1/shop"), "unclosed IPv6")
    expect_value_error(lambda: parse_url("mysql://[]/shop"), "empty IPv6")
    expect_value_error(lambda: parse_url("mysql://[[::1]/shop"), "invalid IPv6")
    expect_value_error(lambda: parse_url("mysql://[::1[::2]/shop"), "invalid IPv6")
    expect_value_error(lambda: parse_url("mysql://::1:3306/shop"), "enclose IPv6")
    expect_value_error(lambda: parse_url("mysql://[::1]extra/shop"), "invalid IPv6")
    expect_value_error(lambda: parse_url("mysql://127.0.0.1]/shop"), "invalid brackets")

def test_database_construction_and_overrides():
    default_db = Database()
    assert default_db.dialect == "mysql"
    assert default_db.host == "127.0.0.1"
    assert default_db.port == 3306
    assert default_db.user == "root"
    assert default_db.password == ""
    assert default_db.database == ""
    assert default_db.connect_timeout == 5.0
    assert default_db.query_timeout == 30.0
    assert default_db._free == 10

    pos_db = Database("127.0.0.2", 3308, "app", "pw", "shop", 6, 2.5, 12.0)
    assert pos_db.host == "127.0.0.2"
    assert pos_db.port == 3308
    assert pos_db.user == "app"
    assert pos_db.password == "pw"
    assert pos_db.database == "shop"
    assert pos_db._free == 6
    assert pos_db.connect_timeout == 2.5
    assert pos_db.query_timeout == 12.0

    kw_db = Database(host="127.0.0.3", port=3309, user="u", password="p", database="d",
                     pool_size=3, connect_timeout=1.5, query_timeout=8.0)
    assert kw_db.host == "127.0.0.3"
    assert kw_db.port == 3309
    assert kw_db.user == "u"
    assert kw_db.password == "p"
    assert kw_db.database == "d"
    assert kw_db._free == 3
    assert kw_db.connect_timeout == 1.5
    assert kw_db.query_timeout == 8.0

    url_db = Database("mysql://app:s%40cret@db.local/shop")
    assert url_db.dialect == "mysql"
    assert url_db.host == "db.local"
    assert url_db.port == 3306
    assert url_db.user == "app"
    assert url_db.password == "s@cret"
    assert url_db.database == "shop"
    assert url_db._free == 10
    assert url_db.connect_timeout == 5.0
    assert url_db.query_timeout == 30.0

    driver_db = Database("mysql+libmysqlclient://127.0.0.1:3307/shop?pool_size=4&connect_timeout=1.5&query_timeout=9.5")
    assert driver_db.user == "root"
    assert driver_db.password == ""
    assert driver_db.port == 3307
    assert driver_db._free == 4
    assert driver_db.connect_timeout == 1.5
    assert driver_db.query_timeout == 9.5

    from_url_db = Database.from_url("mysql://app:secret@127.0.0.1:3307/shop?pool_size=5")
    assert from_url_db.host == "127.0.0.1"
    assert from_url_db.port == 3307
    assert from_url_db.user == "app"
    assert from_url_db.password == "secret"
    assert from_url_db.database == "shop"
    assert from_url_db._free == 5

    overridden = Database("mysql://u1:p1@h1:3307/db1?pool_size=4&connect_timeout=2.0&query_timeout=10.0",
                          host="h2", port=3308, user="u2", password="", database="db2",
                          pool_size=8, connect_timeout=6.0, query_timeout=20.0)
    assert overridden.host == "h2"
    assert overridden.port == 3308
    assert overridden.user == "u2"
    assert overridden.password == ""
    assert overridden.database == "db2"
    assert overridden._free == 8
    assert overridden.connect_timeout == 6.0
    assert overridden.query_timeout == 20.0

    overridden2 = Database.from_url("mysql://u1:p1@h1:3307/db1?pool_size=4",
                                    host="h3", port=3310, password="p3", pool_size=7)
    assert overridden2.host == "h3"
    assert overridden2.port == 3310
    assert overridden2.user == "u1"
    assert overridden2.password == "p3"
    assert overridden2.database == "db1"
    assert overridden2._free == 7

    url_kw = Database(url="mysql://app:pw@127.0.0.1/shop", pool_size=3)
    assert url_kw.host == "127.0.0.1"
    assert url_kw._free == 3

    reset_defaults = Database(
        "mysql://custom:secret@127.0.0.1:3307/shop?pool_size=20&connect_timeout=12.0&query_timeout=60.0",
        port=3306, user="root", database="", pool_size=10, connect_timeout=5.0, query_timeout=30.0,
    )
    assert reset_defaults.port == 3306
    assert reset_defaults.user == "root"
    assert reset_defaults.password == "secret"
    assert reset_defaults.database == ""
    assert reset_defaults._free == 10
    assert reset_defaults.connect_timeout == 5.0
    assert reset_defaults.query_timeout == 30.0

    reset_defaults_from_url = Database.from_url(
        "mysql://custom:secret@127.0.0.1:3307/shop?pool_size=20&connect_timeout=12.0&query_timeout=60.0",
        port=3306, user="root", database="", pool_size=10, connect_timeout=5.0, query_timeout=30.0,
    )
    assert reset_defaults_from_url.port == 3306
    assert reset_defaults_from_url.user == "root"
    assert reset_defaults_from_url.database == ""
    assert reset_defaults_from_url._free == 10
    assert reset_defaults_from_url.connect_timeout == 5.0
    assert reset_defaults_from_url.query_timeout == 30.0

def test_errors():
    expect_value_error(lambda: Database("postgresql://user:pass@localhost:5432/db"), "unsupported database dialect 'postgresql'")
    expect_value_error(lambda: Database.from_url("sqlite://localhost/test.db"), "unsupported database dialect 'sqlite'")
    expect_value_error(lambda: Database("mysql+pymysql://localhost/db"), "unsupported driver 'pymysql'")
    expect_value_error(lambda: Database.from_url("mysql+aiomysql://localhost/db"), "unsupported driver 'aiomysql'")

    expect_value_error(lambda: Database.from_url(""), "missing '://'")
    expect_value_error(lambda: Database.from_url("mysql:localhost/db"), "missing '://'")
    expect_value_error(lambda: Database("://localhost/db"), "missing scheme")
    expect_value_error(lambda: Database("1mysql://localhost/db"), "invalid scheme")
    expect_value_error(lambda: Database("mysql+://localhost/db"), "missing driver")
    expect_value_error(lambda: Database("mysql+a+b://localhost/db"), "invalid scheme")
    expect_value_error(lambda: Database("mysql://"), "missing host")
    expect_value_error(lambda: Database("mysql:///db"), "missing host")
    expect_value_error(lambda: Database("mysql://user:pass@/db"), "missing host")
    expect_value_error(lambda: Database("mysql://user:p#ss@localhost/db"), "fragments")
    expect_value_error(lambda: Database("mysql://localhost/a/b"), "unexpected '/'")
    expect_value_error(lambda: Database("mysql://my host/db"), "whitespace")

    expect_value_error(lambda: Database("mysql://localhost:/db"), "empty port")
    expect_value_error(lambda: Database("mysql://localhost:0/db"), "port out of range")
    expect_value_error(lambda: Database("mysql://localhost:65536/db"), "port out of range")
    expect_value_error(lambda: Database("mysql://localhost:abc/db"), "invalid port")
    expect_value_error(lambda: Database("mysql://localhost:-1/db"), "invalid port")

    expect_value_error(lambda: Database("mysql://localhost/db?unknown=1"), "unknown query parameter 'unknown'")
    expect_value_error(lambda: Database("mysql://localhost/db?ssl=true"), "unknown query parameter 'ssl'")
    expect_value_error(lambda: Database("mysql://localhost/db?pool_size=0"), "pool_size must be at least 1")
    expect_value_error(lambda: Database("mysql://localhost/db?pool_size=-2"), "pool_size must be at least 1")
    expect_value_error(lambda: Database("mysql://localhost/db?pool_size=abc"), "invalid pool_size")
    expect_value_error(lambda: Database("mysql://localhost/db?connect_timeout=0"), "positive finite")
    expect_value_error(lambda: Database("mysql://localhost/db?connect_timeout=-1"), "positive finite")
    expect_value_error(lambda: Database("mysql://localhost/db?connect_timeout=nan"), "positive finite")
    expect_value_error(lambda: Database("mysql://localhost/db?connect_timeout=inf"), "positive finite")
    expect_value_error(lambda: Database("mysql://localhost/db?query_timeout=abc"), "invalid query_timeout")
    expect_value_error(lambda: Database("mysql://localhost/db?flagonly"), "invalid query parameter")
    expect_value_error(lambda: Database("mysql://localhost/db?=val"), "invalid query parameter")
    expect_value_error(lambda: Database("mysql://localhost/db?pool_size=2&"), "empty query parameter")
    expect_value_error(lambda: Database("mysql://localhost/db?pool_size=invalid&pool_size=5"), "duplicate query parameter 'pool_size'")
    expect_value_error(lambda: Database("mysql://localhost/db?pool_size=2&pool_size=4"), "duplicate query parameter 'pool_size'")
    expect_value_error(lambda: Database("mysql://localhost/db?pool_size=2&pool%5Fsize=4"), "duplicate query parameter 'pool_size'")

    expect_value_error(lambda: Database("mysql://user\x00:pw@localhost/db"), "NUL byte")
    expect_value_error(lambda: Database("mysql://user:p%00w@localhost/db"), "NUL byte")
    expect_value_error(lambda: Database("mysql://localhost/d%00b"), "NUL byte")
    expect_value_error(lambda: Database("mysql://localhost/db?pool_size=1%00"), "NUL byte")
    expect_value_error(lambda: Database("mysql://localhost/db", host="127.0.0.1\x00"), "NUL byte")
    expect_value_error(lambda: Database("mysql://localhost/db", user="root\x00"), "NUL byte")
    expect_value_error(lambda: Database("mysql://localhost/db", password="sec\x00ret"), "NUL byte")
    expect_value_error(lambda: Database("mysql://localhost/db", database="shop\x00"), "NUL byte")

    expect_value_error(lambda: Database("127.0.0.1", host="127.0.0.2"), "positional host")
    expect_value_error(lambda: Database("mysql://127.0.0.1/db", url="mysql://127.0.0.2/db"), "positional target")
    expect_value_error(lambda: Database("mysql://127.0.0.1/db", pool_size=0), "pool_size must be at least 1")
    expect_value_error(lambda: Database("mysql://127.0.0.1/db", port=0), "port out of range")
    expect_value_error(lambda: Database("mysql://127.0.0.1/db", port=-1), "port out of range")
    expect_value_error(lambda: Database("mysql://127.0.0.1/db", port=65536), "port out of range")
    expect_value_error(lambda: Database("mysql://127.0.0.1/db", connect_timeout=0.0), "positive finite")
    expect_value_error(lambda: Database("mysql://127.0.0.1/db", connect_timeout=-1.0), "positive finite")
    expect_value_error(lambda: Database("mysql://127.0.0.1/db", connect_timeout=float("nan")), "positive finite")
    expect_value_error(lambda: Database("mysql://127.0.0.1/db", connect_timeout=float("inf")), "positive finite")
    expect_value_error(lambda: Database("mysql://127.0.0.1/db", query_timeout=0.0), "positive finite")
    expect_value_error(lambda: Database("mysql://127.0.0.1/db", query_timeout=-2.0), "positive finite")
    expect_value_error(lambda: Database("mysql://127.0.0.1/db", query_timeout=float("nan")), "positive finite")
    expect_value_error(lambda: Database("mysql://127.0.0.1/db", query_timeout=float("inf")), "positive finite")

test_parse_valid_urls()
test_percent_decoding()
test_ipv6_hosts()
test_database_construction_and_overrides()
test_errors()
print("url_test ok")
