import { memo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Pencil, Trash2 } from "lucide-react";
import { useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Dialog, DialogFooter, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import type { Wishlist, WishlistStock } from "@/types";

type Props = {
  selectedWishlistId: string; // "all" | uuid
  onSelectWishlist: (id: string) => void;
  onOpenStock: (equityId: string, symbol: string) => void;
};

export const WishlistPanel = memo(function WishlistPanel({
  selectedWishlistId,
  onSelectWishlist,
  onOpenStock,
}: Props) {
  const queryClient = useQueryClient();
  const [createOpen, setCreateOpen] = useState(false);
  const [renameOpen, setRenameOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [nameInput, setNameInput] = useState("");

  const listsQuery = useQuery({
    queryKey: ["wishlists"],
    queryFn: api.getWishlists,
    staleTime: 15_000,
  });

  const stocksQuery = useQuery({
    queryKey: ["wishlist-stocks", selectedWishlistId],
    queryFn: () => api.getWishlistStocks(selectedWishlistId),
    enabled: !!selectedWishlistId,
  });

  const lists = listsQuery.data?.data ?? [];
  const selected: Wishlist | undefined = lists.find((w) => w.id === selectedWishlistId);
  const stocks: WishlistStock[] = stocksQuery.data?.data ?? [];

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["wishlists"] });
    queryClient.invalidateQueries({ queryKey: ["wishlist-stocks"] });
    queryClient.invalidateQueries({ queryKey: ["chart-pattern-results"] });
  };

  const createMutation = useMutation({
    mutationFn: () => api.createWishlist(nameInput.trim()),
    onSuccess: (row) => {
      invalidate();
      setCreateOpen(false);
      setNameInput("");
      onSelectWishlist(row.id);
    },
  });

  const renameMutation = useMutation({
    mutationFn: () => api.renameWishlist(selectedWishlistId, nameInput.trim()),
    onSuccess: () => {
      invalidate();
      setRenameOpen(false);
    },
  });

  const deleteMutation = useMutation({
    mutationFn: () => api.deleteWishlist(selectedWishlistId),
    onSuccess: () => {
      invalidate();
      setDeleteOpen(false);
      onSelectWishlist("all");
    },
  });

  const removeMutation = useMutation({
    mutationFn: (equityId: string) =>
      api.removeWishlistStock(selectedWishlistId, equityId),
    onSuccess: invalidate,
  });

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          onClick={() => onSelectWishlist("all")}
          className={cn(
            "px-2.5 py-1 rounded-md text-xs border transition-colors",
            selectedWishlistId === "all"
              ? "bg-primary/20 text-primary border-primary/40"
              : "border-border text-muted-foreground hover:bg-secondary"
          )}
        >
          All
        </button>
        {lists.map((w) => (
          <button
            key={w.id}
            type="button"
            onClick={() => onSelectWishlist(w.id)}
            className={cn(
              "px-2.5 py-1 rounded-md text-xs border transition-colors",
              selectedWishlistId === w.id
                ? "bg-primary/20 text-primary border-primary/40"
                : "border-border text-muted-foreground hover:bg-secondary"
            )}
          >
            {w.name}
            <span className="ml-1 opacity-60">{w.stock_count}</span>
          </button>
        ))}
        <button
          type="button"
          onClick={() => {
            setNameInput("");
            setCreateOpen(true);
          }}
          className="px-2 py-1 rounded-md text-xs border border-dashed border-border text-muted-foreground hover:bg-secondary inline-flex items-center gap-1"
        >
          <Plus className="h-3 w-3" /> Create
        </button>
      </div>

      {selectedWishlistId !== "all" && selected && (
        <div className="flex gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              setNameInput(selected.name);
              setRenameOpen(true);
            }}
          >
            <Pencil className="h-3.5 w-3.5 mr-1" />
            Rename
          </Button>
          <Button variant="outline" size="sm" onClick={() => setDeleteOpen(true)}>
            <Trash2 className="h-3.5 w-3.5 mr-1" />
            Delete
          </Button>
        </div>
      )}

      <div className="rounded-md border border-border overflow-hidden">
        {stocksQuery.isLoading && (
          <div className="p-4 text-sm text-muted-foreground">Loading wishlist…</div>
        )}
        {!stocksQuery.isLoading && stocks.length === 0 && (
          <div className="p-4 text-sm text-muted-foreground">No stocks in this wishlist.</div>
        )}
        {stocks.length > 0 && (
          <table className="w-full text-sm">
            <thead className="bg-secondary/40 text-xs text-muted-foreground">
              <tr>
                <th className="text-left font-medium px-3 py-2">Symbol</th>
                <th className="text-left font-medium px-3 py-2">Name</th>
                {selectedWishlistId === "all" && (
                  <th className="text-left font-medium px-3 py-2">List</th>
                )}
                {selectedWishlistId !== "all" && (
                  <th className="text-right font-medium px-3 py-2"> </th>
                )}
              </tr>
            </thead>
            <tbody>
              {stocks.map((s) => (
                <tr
                  key={s.id}
                  className="border-t border-border/60 hover:bg-secondary/30 cursor-pointer"
                  onClick={() => onOpenStock(s.equity_id, s.symbol ?? "")}
                >
                  <td className="px-3 py-2 font-medium">{s.symbol}</td>
                  <td className="px-3 py-2 text-muted-foreground truncate max-w-[12rem]">
                    {s.company_name}
                  </td>
                  {selectedWishlistId === "all" && (
                    <td className="px-3 py-2 text-xs text-muted-foreground">
                      {s.wishlist_name}
                    </td>
                  )}
                  {selectedWishlistId !== "all" && (
                    <td className="px-3 py-2 text-right">
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={(e) => {
                          e.stopPropagation();
                          removeMutation.mutate(s.equity_id);
                        }}
                      >
                        Remove
                      </Button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <Dialog open={createOpen} onClose={() => setCreateOpen(false)}>
        <DialogTitle>Create wishlist</DialogTitle>
        <input
          className="mt-4 w-full h-9 rounded-md border border-border bg-background px-2 text-sm"
          placeholder="e.g. Breakout Candidates"
          value={nameInput}
          onChange={(e) => setNameInput(e.target.value)}
          autoFocus
        />
        <DialogFooter>
          <Button variant="outline" onClick={() => setCreateOpen(false)}>
            Cancel
          </Button>
          <Button
            disabled={!nameInput.trim() || createMutation.isPending}
            onClick={() => createMutation.mutate()}
          >
            Create
          </Button>
        </DialogFooter>
      </Dialog>

      <Dialog open={renameOpen} onClose={() => setRenameOpen(false)}>
        <DialogTitle>Rename wishlist</DialogTitle>
        <input
          className="mt-4 w-full h-9 rounded-md border border-border bg-background px-2 text-sm"
          value={nameInput}
          onChange={(e) => setNameInput(e.target.value)}
          autoFocus
        />
        <DialogFooter>
          <Button variant="outline" onClick={() => setRenameOpen(false)}>
            Cancel
          </Button>
          <Button
            disabled={!nameInput.trim() || renameMutation.isPending}
            onClick={() => renameMutation.mutate()}
          >
            Save
          </Button>
        </DialogFooter>
      </Dialog>

      <Dialog open={deleteOpen} onClose={() => setDeleteOpen(false)}>
        <DialogTitle>Delete wishlist?</DialogTitle>
        <p className="mt-3 text-sm text-muted-foreground">
          This removes the list and its stock links only. Underlying stock data is kept.
        </p>
        <DialogFooter>
          <Button variant="outline" onClick={() => setDeleteOpen(false)}>
            Cancel
          </Button>
          <Button
            disabled={deleteMutation.isPending}
            onClick={() => deleteMutation.mutate()}
          >
            Delete
          </Button>
        </DialogFooter>
      </Dialog>
    </div>
  );
});

/** Sync selected wishlist id into URL search params. */
export function useWishlistSearchParam(key = "wishlist") {
  const [params, setParams] = useSearchParams();
  const id = params.get(key) || "all";
  const setId = (next: string) => {
    const p = new URLSearchParams(params);
    if (next === "all") p.delete(key);
    else p.set(key, next);
    setParams(p, { replace: true });
  };
  return [id, setId] as const;
}
