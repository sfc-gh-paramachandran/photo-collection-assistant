import streamlit as st
from snowflake.cortex import complete
import json

st.set_page_config(
    page_title="Photo Collection Assistant",
    page_icon="📸",
    layout="wide"
)

st.title("📸 Photo Collection Assistant")
st.caption("Ask questions about your photo collection")

# Initialize connection
@st.cache_resource
def get_snowflake_session():
    return st.connection("snowflake").session()

session = get_snowflake_session()

# Initialize chat history
if "messages" not in st.session_state:
    st.session_state.messages = []

# System prompt for the AI
SYSTEM_PROMPT = """You are a helpful assistant that answers questions about a photo collection stored in Snowflake.

The photo analysis data is in table TEMP.PUBLIC.PHOTO_ANALYSIS with columns:
- FILE_NAME: The image filename
- DESCRIPTION: AI-generated description of the photo
- TAGS: Array of keywords/tags (e.g., ["banking", "document", "financial"])
- PEOPLE_COUNT: Number of people in the photo
- LOCATION_GUESS: Estimated location
- MOOD: Overall mood (formal, professional, etc.)
- OBJECTS_DETECTED: Array of objects found

The photos are stored in stage @TEMP.PUBLIC.PHOTO_STAGE.

When answering questions:
1. First, determine what SQL query would help answer the question
2. Write and execute the SQL query
3. Interpret the results and provide a clear answer
4. If relevant, mention specific file names so the user can view them

Common query patterns:
- Find by tag: WHERE ARRAY_CONTAINS('tagname'::VARIANT, TAGS)
- Search description: WHERE DESCRIPTION ILIKE '%keyword%'
- Count photos: SELECT COUNT(*) FROM TEMP.PUBLIC.PHOTO_ANALYSIS WHERE ...

Always be helpful and provide specific details from the data."""

def get_photo_stats():
    """Get basic stats about the photo collection"""
    result = session.sql("""
        SELECT 
            COUNT(*) as total_photos,
            SUM(PEOPLE_COUNT) as total_people,
            COUNT(DISTINCT MOOD) as unique_moods
        FROM TEMP.PUBLIC.PHOTO_ANALYSIS
    """).collect()
    return result[0] if result else None

def search_photos(query: str) -> str:
    """Search photos based on user query using Cortex to generate SQL"""
    
    # Use Cortex to understand the query and generate SQL
    sql_prompt = f"""Based on this user question about their photo collection, generate a SQL query.

Table: TEMP.PUBLIC.PHOTO_ANALYSIS
Columns: FILE_NAME, DESCRIPTION, TAGS (array), PEOPLE_COUNT, LOCATION_GUESS, MOOD, OBJECTS_DETECTED (array)

User question: {query}

Return ONLY a valid SQL SELECT statement, nothing else. Use ARRAY_CONTAINS for tag searches.
If the question is general (like "what photos do I have"), return a summary query.
Limit results to 10 rows max."""

    try:
        sql_response = complete("claude-3-5-sonnet", sql_prompt, session=session)
        sql_query = sql_response.strip().strip('`').replace('sql\n', '').replace('```', '')
        
        # Execute the generated SQL
        results = session.sql(sql_query).collect()
        
        if not results:
            return "No matching photos found."
        
        # Format results nicely
        output = f"**Query executed:** `{sql_query}`\n\n**Results ({len(results)} photos):**\n\n"
        for row in results[:10]:
            row_dict = row.as_dict()
            if 'FILE_NAME' in row_dict:
                output += f"- **{row_dict.get('FILE_NAME', 'Unknown')}**\n"
                if 'DESCRIPTION' in row_dict:
                    output += f"  - {row_dict.get('DESCRIPTION', 'No description')}\n"
                if 'TAGS' in row_dict and row_dict['TAGS']:
                    tags = json.loads(row_dict['TAGS']) if isinstance(row_dict['TAGS'], str) else row_dict['TAGS']
                    output += f"  - Tags: {', '.join(tags) if tags else 'None'}\n"
                if 'LOCATION_GUESS' in row_dict:
                    output += f"  - Location: {row_dict.get('LOCATION_GUESS', 'Unknown')}\n"
            else:
                # Aggregate query result
                for key, value in row_dict.items():
                    output += f"- **{key}**: {value}\n"
        
        return output
    except Exception as e:
        return f"Error searching photos: {str(e)}"

def answer_question(question: str) -> str:
    """Use Cortex to answer questions about the photo collection"""
    
    # First, get relevant photo data
    search_results = search_photos(question)
    
    # Then, generate a natural language answer
    answer_prompt = f"""{SYSTEM_PROMPT}

User question: {question}

Here are the relevant search results from the database:
{search_results}

Based on these results, provide a helpful, conversational answer to the user's question.
Be specific about what was found and reference actual file names when relevant."""

    response = complete("claude-3-5-sonnet", answer_prompt, session=session, stream=True)
    return response

# Sidebar with stats
with st.sidebar:
    st.header("Collection Stats")
    stats = get_photo_stats()
    if stats:
        st.metric("Total Photos", stats['TOTAL_PHOTOS'])
        st.metric("Total People", stats['TOTAL_PEOPLE'] or 0)
        st.metric("Unique Moods", stats['UNIQUE_MOODS'])
    
    st.divider()
    st.header("Example Questions")
    st.markdown("""
    - What types of documents do I have?
    - Show me all banking documents
    - Find photos related to investments
    - What banks appear in my documents?
    - How many photos are from Karnataka?
    - Show me stock portfolio screenshots
    """)
    
    if st.button("Clear Chat"):
        st.session_state.messages = []
        st.rerun()

# Display chat history
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

# Suggestion chips for new users
if not st.session_state.messages:
    st.info("👋 Ask me anything about your photo collection! I can help you find specific documents, summarize what you have, or answer questions about your photos.")
    
    suggestions = {
        "📊 What's in my collection?": "Give me an overview of what types of photos/documents I have",
        "🏦 Banking documents": "Show me all banking-related documents",
        "📈 Investment photos": "Find all photos related to stocks and investments",
        "📍 Photos by location": "What locations appear in my photos?"
    }
    
    cols = st.columns(len(suggestions))
    for i, (label, query) in enumerate(suggestions.items()):
        if cols[i].button(label, use_container_width=True):
            st.session_state.messages.append({"role": "user", "content": query})
            st.rerun()

# Chat input
if prompt := st.chat_input("Ask about your photos..."):
    # Add user message
    st.session_state.messages.append({"role": "user", "content": prompt})
    
    with st.chat_message("user"):
        st.markdown(prompt)
    
    # Generate response
    with st.chat_message("assistant"):
        with st.spinner("Searching your photos..."):
            response = st.write_stream(answer_question(prompt))
    
    # Save assistant response
    st.session_state.messages.append({"role": "assistant", "content": response})
