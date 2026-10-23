from app.retrieval.adclarity import AdClarityResolver
from app.retrieval.social import GenericResolver, OpenGraphResolver, PinterestResolver, TikTokResolver, XResolver
from app.retrieval.youtube import YouTubeResolver

Resolver = YouTubeResolver | AdClarityResolver | TikTokResolver | PinterestResolver | XResolver | OpenGraphResolver | GenericResolver

RESOLVERS: dict[str, Resolver] = {
    "youtube": YouTubeResolver(),
    "adclarity": AdClarityResolver(),
    "tiktok": TikTokResolver(),
    "pinterest": PinterestResolver(),
    "x": XResolver(),
    "facebook": OpenGraphResolver("facebook"),
    "instagram": OpenGraphResolver("instagram"),
    "generic": GenericResolver(),
}


def resolver_for(platform: str) -> Resolver:
    return RESOLVERS.get(platform, RESOLVERS["generic"])
