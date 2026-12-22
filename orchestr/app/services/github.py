import httpx

from app.security.egress import provider_request


class GitHubError(Exception):
    def __init__(self, status: int, msg: str):
        self.status, self.msg = status, msg


class GitHub:
    def __init__(self, token: str = ""):
        self.h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "CONDUIT-Engine"}
        if token:
            self.h["Authorization"] = f"Bearer {token}"

    async def _req(self, method: str, path: str, **kw):
        try:
            r = await provider_request("api.github.com", method, path, headers=self.h, **kw)
        except (ValueError, TimeoutError, httpx.HTTPError):
            raise GitHubError(502, "GitHub connection unavailable") from None
        if r.status_code >= 300:
            raise GitHubError(r.status_code, "GitHub request failed")  # never echo upstream bodies
        return r.json()

    async def me(self): return await self._req("GET", "/user")
    async def repos(self, page=1):
        return await self._req("GET", "/user/repos", params={"per_page": 30, "page": page, "sort": "updated"})
    async def repo(self, o, r): return await self._req("GET", f"/repos/{o}/{r}")
    async def branches(self, o, r): return await self._req("GET", f"/repos/{o}/{r}/branches", params={"per_page": 100})
    async def branch_sha(self, o, r, b): return (await self._req("GET", f"/repos/{o}/{r}/branches/{b}"))["commit"]["sha"]
    async def branch_protection(self, o, r, b):
        try:
            return await self._req("GET", f"/repos/{o}/{r}/branches/{b}/protection")
        except GitHubError as e:
            if e.status in (403, 404):
                return None
            raise
    async def create_pr(self, o, r, head, base, title, body, *, repository_id, base_sha, candidate, draft=False):
        path = f"/repos/{o}/{r}/pulls"
        try:
            pr = await self._req("POST", path, json={"head": head, "base": base,
                                                     "title": title, "body": body, "draft": draft})
        except GitHubError as exc:
            if exc.status != 422 and exc.status < 500:
                raise
            # A timeout can follow successful creation. Never replay the POST.
            return await self.find_pr(o, r, head, base, repository_id=repository_id,
                                      base_sha=base_sha, candidate=candidate)
        return self._checked_pr(pr, o, r, head, base, repository_id, base_sha, candidate)

    async def find_pr(self, o, r, head, base, *, repository_id, base_sha, candidate):
        rows = await self._req("GET", f"/repos/{o}/{r}/pulls",
                               params={"head": f"{o}:{head}", "base": base, "state": "open"})
        if not isinstance(rows, list) or len(rows) != 1:
            raise GitHubError(409, "Ambiguous provider outcome")
        return self._checked_pr(rows[0], o, r, head, base, repository_id, base_sha, candidate)

    @staticmethod
    def _checked_pr(pr, o, r, head, base, repository_id, base_sha, candidate):
        try:
            number = pr["number"]
            if (type(number) is int and number > 0 and pr["state"] == "open"
                    and pr["html_url"] == f"https://github.com/{o}/{r}/pull/{number}"
                    and pr["base"]["repo"]["id"] == pr["head"]["repo"]["id"] == repository_id
                    and pr["base"]["ref"] == base and pr["base"]["sha"] == base_sha
                    and pr["head"]["ref"] == head and pr["head"]["sha"] == candidate):
                return pr
        except (TypeError, KeyError):
            pass
        raise GitHubError(409, "Provider result differs from reviewed candidate")
