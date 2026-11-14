from src.extractors.shopify import ShopifyExtractor
from src.extractors.jumpseller import JumpsellerExtractor
from src.extractors.woocommerce import WooCommerceExtractor
from src.extractors.cardkingdom import CardKingdomExtractor
from src.extractors.catlotus import CatLotusExtractor
from src.extractors.cartasmagicsur import CartasMagicsurExtractor
from src.extractors.scry_marketplace import ScryMarketplaceExtractor
from src.extractors.tcgfield import TCGFieldExtractor

class ExtractorFactory:
    @staticmethod
    def obtener_extractor(url_tienda: str, tasa_usd_clp: float):
        """Devuelve el extractor que corresponde al dominio, o None si no hay.

        `tasa_usd_clp` es obligatoria y la resuelve el pipeline desde
        `dim_tasa_cambio` (CLAUDE.md, Reglas de Negocio Críticas #3). Antes se
        leía acá desde `src.config`, lo que ataba la conversión del benchmark a
        una constante estática: cualquier edición de esa constante cambiaba la
        tasa de las corridas nuevas sin dejar registro de cuándo.
        """
        url = url_tienda.lower()

        # Clasificación manual basada en la auditoría
        tiendas_shopify = [
            "oasisgames.cl", "paytowin.cl", "gameofmagicsingles.cl", "tiendalacomarca.cl",
        ]
        # reino-eldrazi dejó Shopify por TCGField el 2026-11-14 (ver `tiendas.md`).
        tiendas_tcgfield = ["reino-eldrazi.cl"]
        tiendas_woocommerce = ["huntercardtcg.com", "rhysticbazaar.cl", "lacripta.cl", "cardnexus.cl"]
        tiendas_jumpseller = ["magic4ever.cl", "gamequest.cl", "cartaslafortaleza.cl"]

        if "cardkingdom.com" in url:
            return CardKingdomExtractor(delay_entre_peticiones=0, tasa_usd_clp=tasa_usd_clp)

        elif "catlotus.cl" in url: # <--- Regla dedicada para Cat Lotus
            return CatLotusExtractor(delay_entre_peticiones=2.0)

        # Marketplace: una sola URL que agrega el stock de decenas de vendedores.
        # Va antes que el resto porque su dominio es propio y no comparte motor.
        elif "marketplace.scry.cl" in url:
            return ScryMarketplaceExtractor(delay_entre_peticiones=2.0)

        # Tienda a medida (Next.js): se recorre su catálogo completo una vez por corrida
        elif "cartasmagicsur.cl" in url:
            return CartasMagicsurExtractor(delay_entre_peticiones=2.0)
        
        elif any(dominio in url for dominio in tiendas_tcgfield):
            return TCGFieldExtractor(delay_entre_peticiones=2.0)

        elif any(dominio in url for dominio in tiendas_shopify):
            return ShopifyExtractor(delay_entre_peticiones=1.5)
            
        elif any(dominio in url for dominio in tiendas_jumpseller):
            return JumpsellerExtractor(delay_entre_peticiones=2.0)

        elif any(dominio in url for dominio in tiendas_woocommerce):
            # ¡Ahora sí devolvemos el extractor instanciado!
            return WooCommerceExtractor(delay_entre_peticiones=2.0)
            
        else:
            return None