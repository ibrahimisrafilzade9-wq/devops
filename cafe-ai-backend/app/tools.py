"""OpenAI function-calling alətləri."""

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_menu_link",
            "description": "Müştəri menyuda nə olduğunu, menyunu görmək istədiyini və ya menyu linki soruşduqda işlət.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_location_info",
            "description": "Müştəri məkanın harada yerləşdiyini, ünvanı və ya lokasiya/xəritə linkini soruşduqda işlət.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_reservation",
            "description": (
                "Masa rezervasiyası yaradır. YALNIZ ad, tarix, saat və adam sayı məlum olduqda "
                "və müştəri xülasəni təsdiqlədikdən sonra işlət."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "customer_name": {"type": "string", "description": "Müştərinin adı"},
                    "customer_phone": {"type": "string", "description": "Əlaqə nömrəsi (deyibsə)"},
                    "date": {"type": "string", "description": "YYYY-MM-DD formatında tarix"},
                    "time": {"type": "string", "description": "HH:MM formatında saat (24 saat)"},
                    "guest_count": {"type": "integer", "description": "Adam sayı"},
                    "note": {"type": "string", "description": "Əlavə qeyd (ad günü, terras və s.)"},
                },
                "required": ["customer_name", "date", "time", "guest_count"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_takeaway_order",
            "description": (
                "Özünlə apar sifarişi yaradır. Məhsullar, say və gəlmə vaxtı dəqiqləşdikdən və "
                "müştəri təsdiqlədikdən sonra işlət. Qiyməti server hesablayır."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "description": "Sifariş edilən məhsullar (adlar menyudakı kimi)",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string", "description": "Menyudakı məhsul adı"},
                                "quantity": {"type": "integer", "description": "Miqdar (default 1)"},
                                "size": {"type": "string", "description": "Ölçü/porsiya, menyuda bir neçə variant varsa (məs: S, M, Böyük/Çaynik, 0.5 portion)"},
                            },
                            "required": ["name"],
                        },
                    },
                    "pickup_time": {"type": "string", "description": "Gəlmə vaxtı (məs: 12:30 və ya 15 dəqiqəyə)"},
                    "customer_name": {"type": "string", "description": "Müştərinin adı (deyibsə)"},
                    "note": {"type": "string", "description": "Əlavə qeyd (şəkərsiz, bitki südü və s.)"},
                },
                "required": ["items", "pickup_time"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_human_agent",
            "description": "Müştəri canlı admin/işçi ilə danışmaq istədikdə və ya şikayət/xüsusi tədbir kimi AI-ın həll edə bilməyəcəyi mövzu olduqda işlət.",
            "parameters": {
                "type": "object",
                "properties": {"reason": {"type": "string", "description": "İnsana ötürülmə səbəbi"}},
                "required": ["reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "log_customer_inquiry",
            "description": "Müştərinin soruşduğu əsas mövzunu analitika üçün qeyd et (məs: soyuq matcha, terras, parkinq, vegan menyu).",
            "parameters": {
                "type": "object",
                "properties": {"topic": {"type": "string", "description": "Qısa mövzu adı"}},
                "required": ["topic"],
            },
        },
    },
]
