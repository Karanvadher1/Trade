import { memo } from "react";
import { Bookmark } from "lucide-react";
import {
  WishlistPanel,
  useWishlistSearchParam,
} from "@/components/chart-patterns/WishlistPanel";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

function openStockTab(equityId: string) {
  const url = `/chart-patterns/stocks/${equityId}`;
  window.open(url, "_blank", "noopener,noreferrer");
}

export const WishlistsPage = memo(function WishlistsPage() {
  const [wishlistId, setWishlistId] = useWishlistSearchParam();

  return (
    <div className="p-4 space-y-4 max-w-4xl">
      <div>
        <h1 className="text-xl font-semibold flex items-center gap-2">
          <Bookmark className="h-5 w-5" />
          Wishlists
        </h1>
        <p className="text-sm text-muted-foreground">
          Organize equities into watchlists. Click a stock to open details in a new tab.
        </p>
      </div>

      <Card>
        <CardHeader className="py-3">
          <CardTitle className="text-base">Your lists</CardTitle>
        </CardHeader>
        <CardContent>
          <WishlistPanel
            selectedWishlistId={wishlistId}
            onSelectWishlist={setWishlistId}
            onOpenStock={(equityId) => openStockTab(equityId)}
          />
        </CardContent>
      </Card>
    </div>
  );
});
