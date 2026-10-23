export type SessionSummary = {
	id: string;
	status: string;
	filename: string;
	asset_count: number;
	processed_count: number;
	failed_count: number;
	grouped_count: number;
	pending_count: number;
	processing_count: number;
	ok_count: number;
	error: string | null;
	expires_at: string;
	counts_by_status: Record<string, number>;
	url_column: string | null;
	brand_column: string | null;
};

export type HeaderPreview = {
	headers: string[];
	url_column: string | null;
	brand_column: string | null;
	resumes: boolean;
};

export type AssetCard = {
	id: string;
	source_url: string;
	platform: string;
	media_type: string;
	retrieval_status: string;
	retrieval_error: string | null;
	group_id: string | null;
	group_name: string | null;
	assignment_source: string;
	irrelevant: boolean;
	faulty: boolean;
	row_index: number;
	ocr_text: string | null;
	thumbnail_url: string | null;
	brand: string;
};

export type GroupCard = {
	id: string;
	name: string;
	asset_count: number;
	representative_asset_id: string | null;
	thumbnail_url: string | null;
	created_by: string;
};

export type FeedItem = {
	kind: 'group' | 'asset';
	group: GroupCard | null;
	asset: AssetCard | null;
};

export type FeedPage = {
	items: FeedItem[];
	next_cursor: string | null;
};

export type AssetPage = {
	items: AssetCard[];
	next_cursor: string | null;
};

export type GroupPage = {
	items: GroupCard[];
	next_cursor: string | null;
};

export type TabName = 'all' | 'groups' | 'ungrouped' | 'failed';

export type BrandChip = {
	name: string;
	asset_count: number;
	group_count: number;
};

export type StackCard = {
	id: string;
	name: string;
	asset_count: number;
	representative_asset_id: string | null;
	thumbnail_url: string | null;
	created_by: string;
	members: AssetCard[];
};

export type BrandBox = {
	brand: string;
	brands: BrandChip[];
	stacks: StackCard[];
	loose: AssetCard[];
};

export type MoveOp = {
	asset_id: string;
	group_id?: string;
	brand?: string;
};

export type AssetDetail = {
	id: string;
	source_url: string;
	thumbnail_url: string | null;
	row_index: number;
	faulty: boolean;
	source_columns: Record<string, string>;
};
