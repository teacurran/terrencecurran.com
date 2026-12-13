# terrencecurran.com
#
#   make build              render the site to target/site
#   make serve              render, then serve it at http://localhost:8000
#   make new TITLE="..."    start a draft in src/main/asciidoc/blog/_drafts/
#   make drafts             preview every post/* branch at once, at http://localhost:8001
#   make clean
#
# The build is three steps.  scripts/site.py writes the post lists, Maven
# renders every page with Asciidoctor, then scripts/site.py finishes the pages
# and writes the feed, the sitemap and the old-URL redirects.

MVN ?= ./mvnw
PORT ?= 8000

.PHONY: build
build:
	python3 scripts/site.py pre
	$(MVN) -B -q clean process-resources
	python3 scripts/site.py post

.PHONY: serve
serve: build
	python3 scripts/site.py serve $(PORT)

.PHONY: new
new:
	@test -n "$(TITLE)" || { echo 'usage: make new TITLE="Title of the post"'; exit 2; }
	python3 scripts/site.py new "$(TITLE)"

.PHONY: drafts
drafts:
	scripts/drafts.sh $(DRAFTS_PORT)

.PHONY: clean
clean:
	$(MVN) -B -q clean
