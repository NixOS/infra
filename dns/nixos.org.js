D("nixos.org",
	REG_NONE,
	DnsProvider(DSP_GANDI),

	TXT("@", "apple-domain-verification=OvacO4lGB9A6dBFg"),
	TXT("@", "brevo-code:f580a125e215ecb440363a15cdf47a17"),	
	TXT("@", "google-site-verification=Qp2ww11Hvufxn0pGsHvbU6KgLU_Lpe_LF9vq_i3J8NI"),
	// bluesky account/domain binding
	TXT("_atproto", "did=did:plc:bf43o4nxudgubwt4iljpayb7"),

	CAA_BUILDER({
		label: "@",
		iodef: "mailto:infra+caa@nixos.org",
		iodef_critical: true,
		issue: ["letsencrypt.org"],
		issue_critical: true,
		issuewild: "none",
		issuewild_critical: true,
	}),

	// nixos.org mailing
	MX("@", 10, "umbriel"),
	SPF_BUILDER({
		label: "@",
		parts: [
			"v=spf1",
			"a:umbriel.nixos.org",
			"include:_spf.google.com",
			"-all"
		]
	}),
	DMARC_BUILDER({
		policy: "reject",
		rua: [
			"mailto:dmarc@nixos.org"
		]
	}),
	TXT("nixcon.org._report._dmarc", "v=DMARC1"),

	// discourse
	A("discourse", "195.62.126.31"),
	AAAA("discourse", "2a02:248:101:62::146f"),
	MX("discourse", 10, "mail.nixosdiscourse.fcio.net."),
	DMARC_BUILDER({
		label: "discourse",
		policy: "none",
	}),
	SPF_BUILDER({
		label: "discourse",
		parts: [
			"v=spf1",
			"ip4:185.105.252.151",
			"ip6:2a02:248:101:62::1479",
			"-all"
		]
	}),
	TXT("mail._domainkey.discourse", "v=DKIM1; k=rsa; p=MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDmxDhMfDl6lnueSRCjYiWIDeTAJXR9Yw0PfpBfG7GPUIkMyqy9jVGpb4ECVTt9S1zfpr4dbtCgir781oVwZiwGIWzC8y8XsD37wernQIPN4Yubnrnpw+6lill4uA/AuyU/ghbeZ5lW03pHD//2EW4YEu+Jw4aS4rF0Wtk+BlJRCwIDAQAB"),

	// fastly
	CNAME("_acme-challenge.cache", "k2hql6g4rigivyu6nn.fastly-validations.com."),
	CNAME("_acme-challenge.cache-staging", "kqwx9cvuf7lvjo8u9b.fastly-validations.com."),
	CNAME("_acme-challenge.channels", "9u55qij5w2odiwqxfi.fastly-validations.com."),
	CNAME("_acme-challenge.artifacts", "bsk6mjvi6b1r6wekb0.fastly-validations.com."),
	CNAME("_acme-challenge.releases", "s731ezp9ameh5f349b.fastly-validations.com."),
	CNAME("_acme-challenge.tarballs", "vnqm62k5sjx9jogeqg.fastly-validations.com."),
	CNAME("cache", "dualstack.n.sni.global.fastly.net."),
	CNAME("cache-staging", "dualstack.n.sni.global.fastly.net."),
	CNAME("channels", "dualstack.n.sni.global.fastly.net."),
	CNAME("artifacts", "dualstack.n.sni.global.fastly.net."),
	CNAME("releases", "dualstack.n.sni.global.fastly.net."),
	CNAME("tarballs", "dualstack.n.sni.global.fastly.net."),

	// nixpkgs-update (r-ryantm bot)
	A("nixpkgs-update", "65.21.133.211"),
	AAAA("nixpkgs-update", "2a01:4f9:3b:41d9::1"),
	CNAME("nixpkgs-update-cache", "nixpkgs-update"),
	CNAME("nixpkgs-update-logs", "nixpkgs-update"),

	// hydra.nixos.org
	A("haumea", "46.4.89.205"),
	AAAA("haumea", "2a01:4f8:212:41c9::1"),

	A("mimas", "157.90.104.34"),
	AAAA("mimas", "2a01:4f8:2220:11c8::1"),
	CNAME("hydra", "mimas"),
	CNAME("queue-runner.hydra", "mimas"),

	A("pluto", "37.27.99.100"),
	AAAA("pluto", "2a01:4f9:3070:15e0::1"),
	CNAME("alerts", "pluto", TTL(300)),
	CNAME("grafana", "pluto", TTL(300)),
	CNAME("monitoring", "pluto"),
	CNAME("prometheus", "pluto", TTL(300)),

	A("titan", "159.69.62.224"),
	AAAA("titan", "2a01:4f8:231:e53::1"),

	// hydra builfarm
	AAAA("eager-heisenberg.mac", "2a01:4f8:d1:a027::2"),

	A("elated-minsky.builder", "167.235.95.99"),
	AAAA("elated-minsky.builder", "2a01:4f8:2220:1b03::1"),

	A("enormous-catfish.mac", "142.132.140.199"),
	AAAA("enormous-catfish.mac", "2a01:4f8:261:1305::1"),

	A("goofy-hopcroft.builder", "135.181.225.104"),
	AAAA("goofy-hopcroft.builder", "2a01:4f9:3071:2d8b::1"),

	A("growing-jennet.mac", "23.88.76.75"),
	AAAA("growing-jennet.mac", "2a01:4f8:272:60c0::1"),

	A("hopeful-rivest.builder", "135.181.230.86"),
	AAAA("hopeful-rivest.builder", "2a01:4f9:3080:388f::1"),

	A("intense-heron.mac", "23.88.75.215"),
	AAAA("intense-heron.mac", "2a01:4f8:272:6053::1"),

	AAAA("kind-lumiere.mac", "2a09:9340:808:60a::1"),

	A("maximum-snail.mac", "23.88.76.161"),
	AAAA("maximum-snail.mac", "2a01:4f8:272:6116::1"),

	A("sleepy-brown.builder", "162.55.130.51"),
	AAAA("sleepy-brown.builder", "2a01:4f8:271:5c14::1"),

	A("sweeping-filly.mac", "142.132.141.35"),
	AAAA("sweeping-filly.mac", "2a01:4f8:261:1351::1"),

	// flying circus hosted

	// m1
	AAAA("norwegian-blue.mac", "2a06:3a80:400:802:6f:96f4:938b:739"),

	// m5 pro
	AAAA("unladen-swallow.mac", "2a06:3a80:400:802:79:db1e:f21a:43ef"),
	AAAA("dead-parrot.mac", "2a06:3a80:400:802:1019:5f0f:a628:f793"),
	AAAA("crunchy-frog.mac", "2a06:3a80:400:802:100f:61ab:2676:3b8"),
	AAAA("venezuelan-beaver.mac", "2a06:3a80:400:802:1057:ccd1:ea96:3e73"),

	// hydra staging area
	A("staging-hydra", "130.236.254.207"),
	AAAA("staging-hydra", "2001:6b0:17:f0a0::cf"),
	CNAME("queue-runner.staging-hydra", "staging-hydra"),

	// services infra
	A("caliban", "65.109.26.213"),
	AAAA("caliban", "2a01:4f9:5a:186c::2"),
	CNAME("chat", "caliban"),
	CNAME("debuginfod", "caliban"),
	CNAME("docuseal", "caliban"),
	CNAME("live", "caliban"),
	CNAME("matrix", "caliban"),
	CNAME("maubot.matrix", "caliban"),
	CNAME("msc4284.matrix", "caliban"),
	CNAME("nixpkgs-swh", "caliban"),
	CNAME("survey", "caliban"),
	CNAME("vault", "caliban"),
	CNAME("lasuite-meet", "caliban"),
	DMARC_BUILDER({
		label: "caliban",
		policy: "none"
	}),
	SPF_BUILDER({
		label: "caliban",
		parts: [
			"v=spf1",
			"ip4:65.109.26.213",
			"ip6:2a01:4f9:5a:186c::2",
			"-all"
		]
	}),
	TXT("mail._domainkey.caliban", "v=DKIM1; k=rsa; p=MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDDCLtvNH4Ly+9COXf7InptMvoA7I5O347D7+j+saECt7RRe8yNz4TmhJTyJik+bg7e3+l7EJM0vE6k7xtpGBXACY6CCmg/8EgUi6YnDd126ttJHWpoqO96w4SWX93G+ZnoSC8O5rTPqdaTTkntYDTrw5u5n+7RA8GarZadgmaEzwIDAQAB"),

	A("umbriel", "37.27.20.162"),
	AAAA("umbriel", "2a01:4f9:c011:8fb5::1"),
	// See `nixos.org.mail.key` in `non-critical-infra/modules/mailserver/default.nix`.
	TXT("mail._domainkey", "v=DKIM1; k=rsa; p=MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDcgNq4+Y23GxN8Mdza437tL5DuJJZU1y6VzTCwSi6cBNLyBDci2cmqXx/gm1sA3yv7+h+8/OyJpEgcbCIW/Ygs1XLuECqvXVX8MU6Djn4KY+d2sU1tlUdqvNM86puoneQtjEv9rDsjf3HGqaeOcjetFnQW7H+qcNcaEShxyKztzQIDAQAB"),
	DKIM_BUILDER({
		selector: "r202605",
		keytype: "rsa",
		pubkey: "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAsMhbyIflWa1rx2eaK23vdo1HxQU+CVT8bKfBaRXFIXk51ihrzutyAN0CH8aXUHoiR3MAeDVHE8ftXXh6exrZut9aXZSvBFQBziWJRvVOM9V6oIQqIFSWeac/4rkoWIpvwwaJpc0YBTxosRjnD0C0J9lFWDpuHd6vpXxdZg/YgM7EADP5A4Dlnv3GHxmDvtRK90M20XVBNiCiYVF+9hgncjIhY5B3Nc8n2vZr01aKNPNkYU5CYc7hlmQHyZQqhg1SjmWUex9Uf85WyEGgT4yJV1b0X11tYQHD0h072uNAxpz8dYgII5J46OteQmOmwGh2WqLOa0Vwt5LtAdwIN7BtDQIDAQAB"
	}),
	DKIM_BUILDER({
		selector: "e202605",
		keytype: "ed25519",
		pubkey: "nh8rc3i+m6cwI+TSEaWwqnrOHvGr0GCMZMcNM1LK9aE="
	}),
    DKIM_BUILDER({
		selector: "google",
		keytype: "rsa",
		pubkey: "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA0jodBAzcPpO1cgUlQINvarJ6M/4ZWW7GN0z2l8f/VELn9OZE7YZHVGw1N10m1jkoNjLZESvLE8Fx+35fIid4BW/TAFehyE2T9p0+v76RqcZXlxmarV6OKFJ43zkt8UJ33/tXzt8bpjDdCUDYkpFp50wjjh5+L5dty23W7h5I2fq5R5Euz9CqAYIaLdjBckWhqlseofX+YegfaAbQ7ISzlv1TFB/ey9VEO+HjGR6cdS5AoMtnEwtFt2dvCFZ2Cv5eD0kjS8DNhWBh5C94a9lfk9HUN2C3QM96kSC0JiZnhhhliLDeqyG7Z/AYNfQ34T4TfY+HjDPeEPbyLaL+vgpL0wIDAQAB"
	}),
	CNAME("freescout", "umbriel.nixos.org."),

	// ngi
	A("makemake.ngi", "116.202.113.248"),
	AAAA("makemake.ngi", "2a01:4f8:231:4187::"),
	CNAME("buildbot.ngi", "makemake.ngi.nixos.org."),
	CNAME("cryptpad.ngi", "makemake.ngi.nixos.org."),
	CNAME("cryptpad-sandbox.ngi", "makemake.ngi.nixos.org."),
	CNAME("dev.ngi", "makemake.ngi.nixos.org."),
	CNAME("forms.ngi", "makemake.ngi.nixos.org."),
	CNAME("nixbot.ngi", "makemake.ngi.nixos.org."),
	CNAME("offen.ngi", "makemake.ngi.nixos.org."),
	CNAME("summer", "makemake.ngi.nixos.org."),

	// ngi git-pages
	TXT("_git-pages-challenge.dev.ngi", "2a8644def04db7c934ba3b62e9d00280136a149f5dc5cd4817da5782ce1e398a"),

	A("tracker-staging.security", "65.21.200.158", TTL(300)),
	AAAA("tracker-staging.security", "2a01:4f9:3b:220e:1::11", TTL(300)),

	A("tracker.security", "91.99.31.214", TTL(300)),
	AAAA("tracker.security", "2a01:4f8:1c1b:6921::1", TTL(300)),

	// wiki
	// Fastly, apex records of TLS configuration oZPSgSiY0PM8sNTAAyOZHw.
	// Cannot be a CNAME because of the TXT/MX records on this label.
	A("wiki", "151.101.1.91"),
	A("wiki", "151.101.65.91"),
	A("wiki", "151.101.129.91"),
	A("wiki", "151.101.193.91"),
	AAAA("wiki", "2a04:4e42::347"),
	AAAA("wiki", "2a04:4e42:200::347"),
	AAAA("wiki", "2a04:4e42:400::347"),
	AAAA("wiki", "2a04:4e42:600::347"),
	CNAME("_acme-challenge.wiki", "t605l3x8jg1g15yrlu.fastly-validations.com."),
	// Origin, used by Fastly and for deployments
	A("he1.wiki", "65.21.240.250"),
	AAAA("he1.wiki", "2a01:4f9:c012:8178::1"),
	MX("wiki", 10, "he1.wiki.nixos.org."),
	DMARC_BUILDER({
		label: "wiki",
		policy: "none"
	}),
	SPF_BUILDER({
		label: "wiki",
		parts: [
			"v=spf1",
			"ip4:65.21.240.250",
			"ip6:2a01:4f9:c012:8178::1",
			"-all"
		]
	}),
	TXT("mail._domainkey.wiki", "v=DKIM1; k=rsa; p=MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDa+KjIljYr3q5MWWK7sEYzjR8OcA32zBh9BCPo6/HlY1q2ODTYsmE/FDZWpYMzM5z+ddnuGYdXia322XnZaNpZNoq1TbGYuQ5DsgAEK09CGoLuzONg3PSXTrkG7E2Sd6wstwHGJ5FHxSLKtNoWkknt9F5XAFZgXapO0w54p+BWvwIDAQAB"),

	// github org/domain binding
	TXT("_github-challenge-nixos", "9e10a04a4b"),

	// github pages
	CNAME("mobile", "nixos.github.io."),
	CNAME("ngi", "ngi-nix.github.io."),
	CNAME("reproducible", "nixos.github.io."),

	TXT("_github-pages-challenge-ngi-nix.ngi", "4e8bffbb7ced2aec7be1f8cf3561d6"),
	TXT("_github-pages-challenge-nixos", "f3a423ba6916e972cfb1e74f82f601"),

	// netlify pages
	A("@", "75.2.60.5"),
	A("@", "99.83.231.61"),
	CNAME("brand", "nixos-brand.netlify.app."),
	CNAME("common-styles", "nixos-common-styles.netlify.app."),
	CNAME("docs", "nixos-docs.netlify.app."),
	CNAME("planet", "nixos-planet.netlify.app."),
	CNAME("search", "nixos-search.netlify.app."),
	CNAME("status", "nixos-status.netlify.app."),
	CNAME("weekly", "nixos-weekly.netlify.com."),
	CNAME("www", "nixos-homepage.netlify.app."),

	// MITRE CVE domain verification https://mitre.github.io/mitre-cve-roles/domain-verification/
	// tgerbet / @LeSuisse validation
	TXT("_cveform-cd-challenge", "cveform-cd-verification=0EDs2W-i3wsZF4Q_NMx7lNrAkLozHhlM"),
);
